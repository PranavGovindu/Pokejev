// Replays harness input logs on the pinned Pokemon Showdown simulator and reports where in each game's
// protocol every choice request was issued (log_index in results/season-1/schema/decision.schema.json).
//
// A game's protocol is its spectator log split into lines, with the |t:| timestamp lines removed.
// log_index is the number of protocol lines the battle had emitted when the request reached the side.
// A viewer shows the decision after protocol[log_index - 1], the last line the player had seen, and
// before protocol[log_index], which is always the "|" that opens the battle's response to the choices.
// So protocol[log_index - 1] is |turn|N for a move request, the end of the turn (|upkeep, or a faint
// after it) for a forced switch, and the move that interrupted the turn for a U-turn style switch or a
// Revival Blessing target. Requests issued together (both sides at a turn start, or two forced
// switches) share one index.
//
// The battle runs on the same BattleStream as sim/runner.mjs and is fed the logged lines the way the
// harness fed them: the start and both player lines in one write, then one write per choice. Messages are
// read synchronously as the battle sends them, so each request is counted against exactly the lines sent
// before it.
//
// stdin:  one JSON object per line: {"id": <echoed>, "inputlog": "<inputlog.txt>"}
// stdout: one JSON object per line, in input order:
//         {"id", "spectator": "<replayed spectator log>", "inputlog": "<replayed input log>",
//          "requests": [[side, log_index, turn, kind], ...]}   kind: move | switch | revive
//         or {"id", "error": "<message>"} if the log does not replay cleanly.
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const psDir = process.env.PS_DIR || path.join(here, '..', 'vendor', 'pokemon-showdown');
const require = createRequire(import.meta.url);
const {BattleStream} = require(path.join(psDir, 'dist', 'sim'));
const {extractChannelMessages} = require(path.join(psDir, 'dist', 'sim', 'battle'));

class IndexingStream extends BattleStream {
  constructor() {
    super({noCatch: true});
    this.spectator = '';
    this.protocolLines = 0;
    this.requests = [];
    this.errors = [];
  }

  pushMessage(type, data) {
    if (type === 'update') {
      const chunk = extractChannelMessages(data, [0])[0].join('\n');
      this.spectator += chunk + '\n';
      for (const line of chunk.split('\n')) if (!line.startsWith('|t:|')) this.protocolLines++;
    } else if (type === 'sideupdate') {
      const nl = data.indexOf('\n');
      const side = data.slice(0, nl);
      const message = data.slice(nl + 1);
      if (message.startsWith('|request|')) this.request(side, JSON.parse(message.slice(9)));
      else if (message.startsWith('|error|')) this.errors.push(`${side} ${message}`);
    }
  }

  request(side, req) {
    if (req.wait) return;
    let kind;
    if (req.forceSwitch) kind = req.side.pokemon.some(p => p.reviving) ? 'revive' : 'switch';
    else if (req.active) kind = 'move';
    else throw new Error(`unexpected request for ${side}: ${JSON.stringify(req).slice(0, 200)}`);
    if (req.update) throw new Error(`updated request for ${side}: a logged choice was rejected`);
    this.requests.push([side, this.protocolLines, this.battle.turn, kind]);
  }
}

function replay(inputlog) {
  const lines = inputlog.split('\n');
  if (lines.at(-1) === '') lines.pop();
  if (!lines[0]?.startsWith('>start ') || !lines[1]?.startsWith('>player p1 ') ||
      !lines[2]?.startsWith('>player p2 ')) {
    throw new Error('input log must open with >start, >player p1 and >player p2');
  }
  const stream = new IndexingStream();
  stream.write(lines.slice(0, 3).join('\n'));
  for (const line of lines.slice(3)) {
    if (!/^>p[12] /.test(line)) throw new Error(`unexpected input log line: ${line}`);
    if (stream.battle.ended) throw new Error(`choice after the battle ended: ${line}`);
    stream.write(line);
    if (stream.errors.length) throw new Error(`simulator rejected ${line}: ${stream.errors.join('; ')}`);
  }
  if (!stream.battle.ended) throw new Error('the battle did not end');
  return {spectator: stream.spectator, inputlog: stream.battle.inputLog.join('\n'), requests: stream.requests};
}

const out = obj => process.stdout.write(JSON.stringify(obj) + '\n');
createInterface({input: process.stdin}).on('line', line => {
  if (!line.trim()) return;
  const {id, inputlog} = JSON.parse(line);
  try {
    out({id, ...replay(inputlog)});
  } catch (err) {
    out({id, error: String(err?.stack || err)});
  }
});
