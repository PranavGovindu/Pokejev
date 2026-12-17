// JSON-lines bridge between a Python harness and the Pokemon Showdown BattleStream.
// stdin:  {"cmd":"start","format":..,"seed":..,"p1":{"name","seed"},"p2":{"name","seed"}}
//         {"cmd":"choose","side":"p1","choice":"move 1"}
// stdout: {"type":"side","side":"p1","data":"<protocol chunk>"}
//         {"type":"end","log":"<spectator log>","inputlog":"<input log>"}
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const psDir = process.env.PS_DIR || path.join(here, '..', 'vendor', 'pokemon-showdown');
const require = createRequire(import.meta.url);
const {BattleStream, getPlayerStreams} = require(path.join(psDir, 'dist', 'sim'));

const out = obj => process.stdout.write(JSON.stringify(obj) + '\n');

const battleStream = new BattleStream();
const streams = getPlayerStreams(battleStream);
let spectatorLog = '';

async function pump(side) {
  for await (const chunk of streams[side]) out({type: 'side', side, data: chunk});
}

async function run(start) {
  const pumps = [pump('p1'), pump('p2')];
  const spectator = (async () => {
    for await (const chunk of streams.spectator) spectatorLog += chunk + '\n';
  })();
  const omniscient = (async () => { for await (const _ of streams.omniscient); })();
  void streams.omniscient.write(
    `>start ${JSON.stringify({formatid: start.format, seed: start.seed})}\n` +
    `>player p1 ${JSON.stringify(start.p1)}\n` +
    `>player p2 ${JSON.stringify(start.p2)}`
  );
  await Promise.all([...pumps, spectator, omniscient]);
  const inputLog = battleStream.battle ? battleStream.battle.inputLog.join('\n') : '';
  out({type: 'end', log: spectatorLog, inputlog: inputLog});
}

const rl = createInterface({input: process.stdin});
rl.on('line', line => {
  if (!line.trim()) return;
  const msg = JSON.parse(line);
  if (msg.cmd === 'start') {
    run(msg).catch(err => { out({type: 'fatal', error: String(err?.stack || err)}); process.exit(1); });
  } else if (msg.cmd === 'choose') {
    if (!battleStream.atEOF) void streams[msg.side].write(msg.choice);
  } else if (msg.cmd === 'quit') {
    end();
  }
});
let ended = false;
function end() {
  if (ended || battleStream.atEOF) return;
  ended = true;
  try { void streams.omniscient.writeEnd(); } catch {}
}
rl.on('close', end);
