#!/usr/bin/env node
/**
 * Pole Formula post-race update pipeline (Node >= 20, zero external dependencies).
 *
 * Uses a StorageAdapter interface so the core detection, fetching, cross-check,
 * and diff logic can run locally (LocalFileStore) or in a Cloudflare Worker cron
 * (backed by R2 or D1).
 *
 * Usage:
 *   node scripts/update-latest.mjs [--season 2026] [--dry-run]
 */

import fs from "node:fs/promises";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const USER_AGENT = "PoleFormulaArchiveBot/1.0 (https://poleformula.com; archive@poleformula.com)";
const MIN_DELAY_MS = 3050;
const lastRequestByHost = new Map();
const robotsCache = new Map();

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForHost(host, delayMs = MIN_DELAY_MS) {
  const prev = lastRequestByHost.get(host);
  if (prev !== undefined) {
    const elapsed = Date.now() - prev;
    if (elapsed < delayMs) {
      await sleep(delayMs - elapsed);
    }
  }
  lastRequestByHost.set(host, Date.now());
}

async function checkRobotsAllowed(targetUrl, { fetchImpl = globalThis.fetch, minDelayMs = MIN_DELAY_MS, useCache = true } = {}) {
  const u = new URL(targetUrl);
  const origin = u.origin;
  if (!useCache || !robotsCache.has(origin)) {
    await waitForHost(u.host, minDelayMs);
    try {
      const resp = await fetchImpl(`${origin}/robots.txt`, {
        headers: { "User-Agent": USER_AGENT },
      });
      const text = resp.ok ? await resp.text() : "";
      const disallows = [];
      let inWildcard = false;
      let crawlDelayMs = minDelayMs;
      for (const rawLine of text.split(/\r?\n/)) {
        const line = rawLine.split("#")[0].trim();
        if (!line) continue;
        const [k, ...rest] = line.split(":");
        const key = k.trim().toLowerCase();
        const val = rest.join(":").trim();
        if (key === "user-agent") {
          inWildcard = val === "*";
        } else if (inWildcard && key === "disallow" && val) {
          disallows.push(val);
        } else if (inWildcard && key === "crawl-delay" && val) {
          const sec = Number(val);
          if (!Number.isNaN(sec)) {
            crawlDelayMs = Math.max(minDelayMs, sec * 1000);
          }
        }
      }
      if (useCache) robotsCache.set(origin, { disallows, crawlDelayMs });
      else {
        const pathWithQuery = u.pathname + u.search;
        for (const d of disallows) {
          if (pathWithQuery.startsWith(d)) {
            throw new Error(`Blocked by robots.txt (${d}): ${targetUrl}`);
          }
        }
        return crawlDelayMs;
      }
    } catch (err) {
      if (String(err?.message || "").startsWith("Blocked by robots.txt")) throw err;
      if (useCache) robotsCache.set(origin, { disallows: [], crawlDelayMs: minDelayMs });
    }
  }
  const rules = robotsCache.get(origin) || { disallows: [], crawlDelayMs: minDelayMs };
  const pathWithQuery = u.pathname + u.search;
  for (const d of rules.disallows) {
    if (pathWithQuery.startsWith(d)) {
      throw new Error(`Blocked by robots.txt (${d}): ${targetUrl}`);
    }
  }
  return rules.crawlDelayMs;
}

async function rateLimitedFetch(url, accept = "*/*", opts = {}) {
  const fetchImpl = opts.fetchImpl || globalThis.fetch;
  const minDelayMs = opts.minDelayMs ?? MIN_DELAY_MS;
  const u = new URL(url);
  const delayMs = await checkRobotsAllowed(url, { fetchImpl, minDelayMs, useCache: opts.useCache ?? true });
  await waitForHost(u.host, delayMs);
  const resp = await fetchImpl(url, {
    headers: {
      "User-Agent": USER_AGENT,
      Accept: accept,
    },
  });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} fetching ${url}`);
  }
  return resp;
}

/**
 * Storage interface abstracted from local filesystem so Cloudflare Workers
 * can swap in an R2Store or D1Store implementation.
 */
export class LocalFileStore {
  constructor(rootDir) {
    this.rootDir = rootDir;
  }

  async exists(relPath) {
    try {
      await fs.access(path.join(this.rootDir, relPath));
      return true;
    } catch {
      return false;
    }
  }

  async readJson(relPath) {
    const raw = await fs.readFile(path.join(this.rootDir, relPath), "utf8");
    return JSON.parse(raw);
  }

  async writeJson(relPath, obj) {
    const abs = path.join(this.rootDir, relPath);
    await fs.mkdir(path.dirname(abs), { recursive: true });
    await fs.writeFile(abs, JSON.stringify(obj, null, 2) + "\n", "utf8");
  }

  async writeText(relPath, text) {
    const abs = path.join(this.rootDir, relPath);
    await fs.mkdir(path.dirname(abs), { recursive: true });
    await fs.writeFile(abs, text, "utf8");
  }

  async listDirs(relPath) {
    const abs = path.join(this.rootDir, relPath);
    const entries = await fs.readdir(abs, { withFileTypes: true });
    return entries.filter((e) => e.isDirectory()).map((e) => e.name).sort();
  }
}

function slugify(name) {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function stripTags(html) {
  return html
    .replace(/<sup[^>]*>.*?<\/sup>/gis, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&#\d+;/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function parseWikipediaRaceClassification(html) {
  const tableMatches = [...html.matchAll(/<table[^>]*class="[^"]*wikitable[^"]*"[^>]*>([\s\S]*?)<\/table>/gi)];
  for (const tm of tableMatches) {
    const tableHtml = tm[1];
    const rowMatches = [...tableHtml.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/gi)];
    if (rowMatches.length < 5) continue;
    const headerCells = [...rowMatches[0][1].matchAll(/<t[hd][^>]*>([\s\S]*?)<\/t[hd]>/gi)].map((m) => stripTags(m[1]).toLowerCase());
    if (!headerCells.includes("driver") || !headerCells.includes("laps") || !headerCells.some((h) => h.includes("time/retired"))) {
      continue;
    }
    const rows = [];
    for (let i = 1; i < rowMatches.length; i++) {
      const cells = [...rowMatches[i][1].matchAll(/<t[hd][^>]*>([\s\S]*?)<\/t[hd]>/gi)].map((m) => stripTags(m[1]));
      if (cells.length < 7) continue;
      if (/^(source|fastest lap|note)/i.test(cells[0])) continue;
      rows.push({
        pos: cells[0],
        number: cells[1],
        driver: cells[2],
        constructor: cells[3],
        laps: cells[4],
        timeOrRetired: cells[5],
        grid: cells[6],
        points: cells[7] || "0",
      });
    }
    if (rows.length > 0) return rows;
  }
  return [];
}

function normDriver(name) {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\bandrea kimi antonelli\b/i, "kimi antonelli")
    .replace(/\bcarlos sainz jr\.?\b/i, "carlos sainz")
    .replace(/[^a-z0-9 ]+/gi, " ")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

export async function runUpdate(
  store,
  {
    season = "2026",
    dryRun = false,
    runLocalScripts = true,
    repoRoot = ".",
    fetchImpl = globalThis.fetch,
    minDelayMs = MIN_DELAY_MS,
    useRobotsCache = true,
  } = {},
) {
  const nowUtc = new Date().toISOString();
  const todayUtc = nowUtc.slice(0, 10);
  const calPath = `seasons/${season}/calendar.json`;
  const cal = await store.readJson(calPath);
  const calRaces = cal?.MRData?.RaceTable?.Races || [];

  const pendingRounds = [];
  for (const r of calRaces) {
    const rnd = Number(r.round);
    let slug = slugify(r.raceName);
    if (season === "2026" && rnd === 16 && !(await store.exists(`seasons/${season}/races/${slug}/results.json`))) {
      slug = "bahrain-grand-prix-in-malaysia";
    }
    const resRel = `seasons/${season}/races/${slug}/results.json`;
    let hasResults = false;
    if (await store.exists(resRel)) {
      const resJson = await store.readJson(resRel);
      const rlist = resJson?.MRData?.RaceTable?.Races || [];
      hasResults = Boolean(rlist.length && rlist[0].Results && rlist[0].Results.length > 0);
    }
    if (!hasResults && r.date <= todayUtc) {
      pendingRounds.push({ round: rnd, raceName: r.raceName, date: r.date, slug, url: r.url, circuit: r.Circuit });
    }
  }

  const diffReport = {
    season,
    checked_at: nowUtc,
    today_utc: todayUtc,
    pending_rounds_detected: pendingRounds.map((r) => ({ round: r.round, raceName: r.raceName, date: r.date })),
    updated_rounds: [],
    mismatches: [],
    audit_exit_code: 0,
    derive_exit_code: 0,
  };

  for (const pr of pendingRounds) {
    let wikiUrl = pr.url || `https://en.wikipedia.org/wiki/${season}_${pr.raceName.replace(/\s+/g, "_")}`;
    if (wikiUrl.startsWith("http://")) wikiUrl = "https://" + wikiUrl.slice(7);

    // Fetch Wikipedia primary reusable copy (CC BY-SA 4.0)
    const fetchOpts = { fetchImpl, minDelayMs, useCache: useRobotsCache };
    const wikiResp = await rateLimitedFetch(wikiUrl, "text/html", fetchOpts);
    const wikiHtml = await wikiResp.text();
    const wikiRows = parseWikipediaRaceClassification(wikiHtml);
    if (wikiRows.length === 0) {
      diffReport.mismatches.push({
        round: pr.round,
        raceName: pr.raceName,
        reason: "Race date passed but Wikipedia classification table is not yet populated.",
      });
      continue;
    }

    // Read-only cross-check against Jolpica
    const jolpicaUrl = `https://api.jolpi.ca/ergast/f1/${season}/${pr.round}/results.json?limit=100`;
    const jResp = await rateLimitedFetch(jolpicaUrl, "application/json", fetchOpts);
    const jData = await jResp.json();
    const jRows = jData?.MRData?.RaceTable?.Races?.[0]?.Results || [];
    const wikiTop3 = wikiRows.slice(0, 3).map((x) => normDriver(x.driver));
    const jTop3 = jRows.slice(0, 3).map((x) => normDriver(`${x.Driver.givenName} ${x.Driver.familyName}`));
    const podiumMatch = jRows.length > 0 && wikiRows.length === jRows.length && wikiTop3.every((d, i) => d === jTop3[i]);

    if (!podiumMatch) {
      diffReport.mismatches.push({
        round: pr.round,
        raceName: pr.raceName,
        reason: "Wikipedia vs Jolpica podium or row-count mismatch",
        wiki_rows: wikiRows.length,
        jolpica_rows: jRows.length,
        wiki_top3: wikiTop3,
        jolpica_top3: jTop3,
      });
    }

    if (!dryRun && podiumMatch) {
      const jByName = new Map();
      const jByNum = new Map();
      for (const jr of jRows) {
        const jName = normDriver(`${jr?.Driver?.givenName || ""} ${jr?.Driver?.familyName || ""}`);
        if (jName) jByName.set(jName, jr);
        if (jr?.number) jByNum.set(String(jr.number).trim(), jr);
      }

      // Build reusable CC BY-SA 4.0 results.json from Wikipedia row data (Jolpica was read-only cross-check only for ID alignment & podium agreement).
      const mappedResults = wikiRows.map((wr, idx) => {
        const parts = wr.driver.trim().split(/\s+/);
        const givenName = parts.length > 1 ? parts.slice(0, -1).join(" ") : "";
        const familyName = parts.length > 0 ? parts[parts.length - 1] : wr.driver;
        const jMatch = jByName.get(normDriver(wr.driver)) || jByNum.get(String(wr.number).trim());
        const canonicalDriverId = jMatch?.Driver?.driverId || slugify(familyName).replace(/-/g, "_");
        const canonicalConstructorId = jMatch?.Constructor?.constructorId || slugify(wr.constructor).replace(/-/g, "_");
        const canonicalConstructorName = jMatch?.Constructor?.name || wr.constructor;
        return {
          number: wr.number,
          position: String(idx + 1),
          positionText: wr.pos.toUpperCase() === "RET" ? "R" : wr.pos,
          points: wr.points || "0",
          Driver: {
            driverId: canonicalDriverId,
            givenName: jMatch?.Driver?.givenName || givenName,
            familyName: jMatch?.Driver?.familyName || familyName,
          },
          Constructor: {
            constructorId: canonicalConstructorId,
            name: canonicalConstructorName,
          },
          grid: wr.grid.replace(/[^0-9]/g, "") || "0",
          laps: wr.laps,
          status: wr.timeOrRetired,
        };
      });
      const resDoc = {
        MRData: {
          xmlns: "",
          series: "f1",
          url: wikiUrl,
          limit: "100",
          offset: "0",
          total: String(mappedResults.length),
          origin: "wikipedia",
          source_name: "Wikipedia",
          source_url: wikiUrl,
          licence: "CC BY-SA 4.0",
          retrieved_at: nowUtc,
          verified: true,
          RaceTable: {
            season,
            round: String(pr.round),
            Races: [
              {
                season,
                round: String(pr.round),
                url: wikiUrl,
                raceName: pr.raceName,
                Circuit: pr.circuit,
                date: pr.date,
                Results: mappedResults,
              },
            ],
          },
        },
      };
      await store.writeJson(`seasons/${season}/races/${pr.slug}/results.json`, resDoc);
      if (typeof store.writeText === "function") {
        const podiumLines = mappedResults
          .slice(0, 3)
          .map((r, i) => `${i + 1}. ${r.Driver.givenName} ${r.Driver.familyName} (${r.Constructor.name})`)
          .join("\n");
        const noteBody = [
          `# ${season} Round ${pr.round}: ${pr.raceName}`,
          "",
          `- **Date:** ${pr.date}`,
          `- **Circuit:** ${pr.circuit?.circuitName || ""}`,
          `- **Primary Source:** ${wikiUrl} (CC BY-SA 4.0)`,
          `- **Cross-check Source:** ${jolpicaUrl} (read-only podium & count match)`,
          `- **Retrieved (UTC):** ${nowUtc}`,
          "",
          "## Podium",
          podiumLines,
          "",
        ].join("\n");
        await store.writeText(`seasons/${season}/races/${pr.slug}/notes.md`, noteBody);
      }
      diffReport.updated_rounds.push({
        round: pr.round,
        slug: pr.slug,
        raceName: pr.raceName,
        rows: mappedResults.length,
        winner: wikiRows[0].driver,
      });
    }
  }

  if (runLocalScripts && !dryRun) {
    if (diffReport.updated_rounds.length > 0) {
      const t2 = spawnSync("python", ["scripts/fetch_parse_t2.py", "--seasons", season, "--refresh-season-pages"], { cwd: repoRoot, encoding: "utf8" });
      if (t2.status !== 0) diffReport.mismatches.push({ stage: "fetch_parse_t2", stderr: t2.stderr });
      if (Number(season) >= 2011) {
        const tb = spawnSync("python", ["scripts/fetch_pitstops_b.py", "--seasons", season, "--merge-existing"], { cwd: repoRoot, encoding: "utf8" });
        if (tb.status !== 0) diffReport.mismatches.push({ stage: "fetch_pitstops_b", stderr: tb.stderr });
      }
      const t3 = spawnSync("python", ["scripts/build_standings_t3.py"], { cwd: repoRoot, encoding: "utf8" });
      if (t3.status !== 0) diffReport.mismatches.push({ stage: "standings", stderr: t3.stderr });
      const t4 = spawnSync("python", ["scripts/build_entities_t4.py", "--recompute-all"], { cwd: repoRoot, encoding: "utf8" });
      if (t4.status !== 0) diffReport.mismatches.push({ stage: "entities", stderr: t4.stderr });
    }
    const audit = spawnSync("python", ["scripts/audit.py"], { cwd: repoRoot, encoding: "utf8" });
    diffReport.audit_exit_code = audit.status ?? 1;
    const derive = spawnSync("python", ["scripts/derive/build_all.py"], { cwd: repoRoot, encoding: "utf8" });
    diffReport.derive_exit_code = derive.status ?? 1;
    if (diffReport.updated_rounds.length > 0) {
      const t8 = spawnSync("python", ["scripts/build_housekeeping_t8.py"], { cwd: repoRoot, encoding: "utf8" });
      if (t8.status !== 0) diffReport.mismatches.push({ stage: "housekeeping", stderr: t8.stderr });
    }
  }

  diffReport.exit_code =
    diffReport.mismatches.length > 0 ||
    diffReport.audit_exit_code !== 0 ||
    diffReport.derive_exit_code !== 0
      ? 1
      : 0;

  await store.writeJson(`audit/update-${todayUtc}.json`, diffReport);
  return diffReport;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const seasonIdx = args.indexOf("--season");
  const season = seasonIdx >= 0 ? args[seasonIdx + 1] : "2026";
  const dryRun = args.includes("--dry-run");
  const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const store = new LocalFileStore(repoRoot);

  runUpdate(store, { season, dryRun, repoRoot })
    .then((report) => {
      console.log(JSON.stringify(report, null, 2));
      process.exit(report.exit_code);
    })
    .catch((err) => {
      console.error(err);
      process.exit(1);
    });
}
