// Replays input logs on the pinned simulator and captures what each player's stream received.
//   node sim/golden_capture.mjs < games.jsonl > captures.jsonl
// Batched over JSON lines, one game per line, answered in input order:
// stdin:  {"id": <any>, "inputlog": "<input log text>"}
// stdout: {"id", "chunks": [[side, data], ...], "inputlog": "<the battle's input log>", "spectator": "<spectator log>"}
//         or {"id", "error": "<message>"} when a replay fails.
// chunks holds every message the p1 and p2 player streams emitted, in global arrival order, which is exactly
// what sim/runner.mjs forwards to the harness. Choices are written one per macrotask, as they arrive from the
// harness in a live game, so chunk boundaries and order match the live game. Nothing is normalised: the |t:|
// lines carry the wall clock of this replay.
import fs from 'node:fs';
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const psDir = process.env.PS_DIR || path.join(here, '..', 'vendor', 'pokemon-showdown');
const require = createRequire(import.meta.url);
const {BattleStream, getPlayerStreams} = require(path.join(psDir, 'dist', 'sim'));

const tick = () => new Promise(resolve => setImmediate(resolve));

export async function replay(inputlog) {
  const lines = inputlog.split('\n').filter(Boolean);
  let i = 0;
  while (i < lines.length && /^>(start|player) /.test(lines[i])) i++;
  if (!i) throw new Error('input log does not start with >start');
  const battleStream = new BattleStream();
  const streams = getPlayerStreams(battleStream);
  const chunks = [];
  let spectator = '';
  const readers = [
    ...['p1', 'p2'].map(async side => { for await (const data of streams[side]) chunks.push([side, data]); }),
    (async () => { for await (const chunk of streams.spectator) spectator += chunk + '\n'; })(),
    (async () => { for await (const _ of streams.omniscient); })(),
  ];
  try {
    void streams.omniscient.write(lines.slice(0, i).join('\n'));
    await tick();
    for (; i < lines.length; i++) {
      const m = /^>(p[12]) (.+)$/.exec(lines[i]);
      if (!m) throw new Error(`unexpected input log line: ${lines[i]}`);
      if (battleStream.atEOF) throw new Error(`battle ended before: ${lines[i]}`);
      void streams[m[1]].write(m[2]);
      await tick();
    }
  } finally {
    if (!battleStream.atEOF) void streams.omniscient.writeEnd();
    await Promise.all(readers);
  }
  return {chunks, inputlog: battleStream.battle ? battleStream.battle.inputLog.join('\n') : '', spectator};
}

if (fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const out = obj => new Promise(resolve => {
    if (process.stdout.write(JSON.stringify(obj) + '\n')) resolve();
    else process.stdout.once('drain', resolve);
  });
  for await (const line of createInterface({input: process.stdin, crlfDelay: Infinity})) {
    if (!line.trim()) continue;
    const {id, inputlog} = JSON.parse(line);
    try {
      await out({id, ...(await replay(inputlog))});
    } catch (err) {
      await out({id, error: String(err?.stack || err)});
    }
  }
}
