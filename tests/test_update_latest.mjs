import test from "node:test";
import assert from "node:assert/strict";
import { runUpdate } from "../scripts/update-latest.mjs";

class InMemoryStore {
  constructor(initial = {}) {
    this.files = new Map(Object.entries(initial));
  }

  async exists(relPath) {
    return this.files.has(relPath);
  }

  async readJson(relPath) {
    if (!this.files.has(relPath)) {
      throw new Error(`Missing key: ${relPath}`);
    }
    return structuredClone(this.files.get(relPath));
  }

  async writeJson(relPath, obj) {
    this.files.set(relPath, structuredClone(obj));
  }

  async listDirs(relPath) {
    const prefix = relPath.endsWith("/") ? relPath : `${relPath}/`;
    const dirs = new Set();
    for (const key of this.files.keys()) {
      if (key.startsWith(prefix)) {
        const rest = key.slice(prefix.length).split("/")[0];
        if (rest) dirs.add(rest);
      }
    }
    return [...dirs].sort();
  }
}

function makeWikiHtml(top3Drivers) {
  const rows = top3Drivers
    .map(
      (name, idx) =>
        `<tr><td>${idx + 1}</td><td>${idx + 1}</td><td>${name}</td><td>Mercedes</td><td>57</td><td>1:30:00</td><td>${idx + 1}</td><td>${25 - idx * 7}</td></tr>`,
    )
    .join("");
  return `<table class="wikitable"><tr><th>Pos.</th><th>No.</th><th>Driver</th><th>Constructor</th><th>Laps</th><th>Time/Retired</th><th>Grid</th><th>Points</th></tr>${rows}</table>`;
}

function makeMockFetch({ wikiDrivers, jolpicaDrivers }) {
  return async (url) => {
    if (url.endsWith("/robots.txt")) {
      return new Response("User-agent: *\nAllow: /\n", { status: 200 });
    }
    if (url.includes("en.wikipedia.org")) {
      return new Response(makeWikiHtml(wikiDrivers), { status: 200 });
    }
    if (url.includes("api.jolpi.ca")) {
      const Results = jolpicaDrivers.map((name, idx) => {
        const parts = name.split(" ");
        return {
          position: String(idx + 1),
          Driver: {
            driverId: parts[parts.length - 1].toLowerCase(),
            givenName: parts.slice(0, -1).join(" "),
            familyName: parts[parts.length - 1],
          },
          Constructor: { constructorId: "mercedes", name: "Mercedes" },
        };
      });
      return new Response(
        JSON.stringify({ MRData: { RaceTable: { Races: [{ Results }] } } }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    throw new Error(`Unexpected URL: ${url}`);
  };
}

test("Worker-compatible InMemoryStore writes CC BY-SA 4.0 round on agreement", async () => {
  const store = new InMemoryStore({
    "seasons/2026/calendar.json": {
      MRData: {
        RaceTable: {
          Races: [
            {
              round: "23",
              raceName: "Abu Dhabi Grand Prix",
              date: "2020-01-01",
              url: "https://en.wikipedia.org/wiki/2026_Abu_Dhabi_Grand_Prix",
              Circuit: { circuitId: "yas_marina", circuitName: "Yas Marina Circuit" },
            },
          ],
        },
      },
    },
  });

  const report = await runUpdate(store, {
    season: "2026",
    dryRun: false,
    runLocalScripts: false,
    minDelayMs: 0,
    useRobotsCache: false,
    fetchImpl: makeMockFetch({
      wikiDrivers: [
        "Kimi Antonelli",
        "George Russell",
        "Max Verstappen",
        "Charles Leclerc",
        "Lando Norris",
      ],
      jolpicaDrivers: [
        "Andrea Kimi Antonelli",
        "George Russell",
        "Max Verstappen",
        "Charles Leclerc",
        "Lando Norris",
      ],
    }),
  });

  assert.equal(report.exit_code, 0);
  assert.equal(report.updated_rounds.length, 1);
  assert.equal(report.mismatches.length, 0);
  const written = await store.readJson("seasons/2026/races/abu-dhabi-grand-prix/results.json");
  assert.equal(written.MRData.origin, "wikipedia");
  assert.equal(written.MRData.licence, "CC BY-SA 4.0");
  assert.equal(written.MRData.RaceTable.Races[0].Results.length, 5);
});

test("Exits non-zero when Wikipedia and Jolpica podium disagree", async () => {
  const store = new InMemoryStore({
    "seasons/2026/calendar.json": {
      MRData: {
        RaceTable: {
          Races: [
            {
              round: "23",
              raceName: "Abu Dhabi Grand Prix",
              date: "2020-01-01",
              url: "https://en.wikipedia.org/wiki/2026_Abu_Dhabi_Grand_Prix",
              Circuit: { circuitId: "yas_marina", circuitName: "Yas Marina Circuit" },
            },
          ],
        },
      },
    },
  });

  const report = await runUpdate(store, {
    season: "2026",
    dryRun: false,
    runLocalScripts: false,
    minDelayMs: 0,
    useRobotsCache: false,
    fetchImpl: makeMockFetch({
      wikiDrivers: [
        "Charles Leclerc",
        "George Russell",
        "Max Verstappen",
        "Lando Norris",
        "Oscar Piastri",
      ],
      jolpicaDrivers: [
        "Kimi Antonelli",
        "George Russell",
        "Max Verstappen",
        "Lando Norris",
        "Oscar Piastri",
      ],
    }),
  });

  assert.equal(report.exit_code, 1);
  assert.equal(report.updated_rounds.length, 0);
  assert.equal(report.mismatches.length, 1);
  assert.equal(await store.exists("seasons/2026/races/abu-dhabi-grand-prix/results.json"), false);
});
