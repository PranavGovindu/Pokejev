// Narrates replays with @pkmn/view's LogFormatter (narration in results/season-1/schema/replay.schema.json):
// one entry per protocol line, the plain text a spectator reads for that line, or null where the line shows
// no text.
//
// The formatter speaks from p1's side, as Showdown narrates a battle to its spectators: p2's Pokemon are
// "the opposing ...", and p1's switch-ins read "Go! ...". @pkmn/client's Battle tracks the state the
// formatter needs (HP lost, weather, who switched out); the formatter sees each line before the tracker
// applies it, as it requires. Lines marked [silent] stay null, as the Showdown client leaves them out of
// its battle log, but still update the tracker. Players appear under their display names: the |player|
// and |win| lines are passed on with the names replaced; the protocol itself is never changed.
//
// The formatter's markup becomes plain text: **bold** and ||hint|| markers are dropped, "== Turn 5 =="
// becomes "Turn 5", and the parentheses around secondary lines such as "(Entei lost 50% of its health!)"
// are removed. A line that prints several messages keeps one message per line, joined by "\n".
//
// stdin:  one JSON object per line: {"id": <echoed>, "protocol": ["|gametype|singles", ...],
//         "names": {"p1": "<display name>", "p2": "<display name>"}}
// stdout: one JSON object per line, in input order: {"id", "narration": [string | null, ...]},
//         or {"id", "error": "<message>"}.
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';

const require = createRequire(import.meta.url);
const {Battle} = require('@pkmn/client');
const {Generations} = require('@pkmn/data');
const {Dex} = require('@pkmn/dex');
const {Protocol} = require('@pkmn/protocol');
const {LogFormatter} = require('@pkmn/view');

const gens = new Generations(Dex);

function wrapped(line) {
  if (!line.startsWith('(') || !line.endsWith(')')) return false;
  let depth = 0;
  for (let i = 0; i < line.length; i++) {
    if (line[i] === '(') depth++;
    else if (line[i] === ')' && --depth === 0 && i < line.length - 1) return false;
  }
  return depth === 0;
}

function plain(text) {
  const out = [];
  for (const raw of text.split('\n')) {
    let line = raw.replace(/\|\|([^|]*)\|\|([^|]*)\|\|/g, '$2').replaceAll('**', '').trim();
    const heading = /^==\s*(.*?)\s*==$/.exec(line);
    if (heading) line = heading[1];
    else if (raw.startsWith('  ') && wrapped(line)) line = line.slice(1, -1).trim();
    if (line) out.push(line);
  }
  return out.length ? out.join('\n') : null;
}

function narrate(protocol, names) {
  const battle = new Battle(gens);
  const formatter = new LogFormatter('p1', battle);
  const shown = new Map();
  return protocol.map(line => {
    const parsed = Protocol.parseBattleLine(line);
    const args = [...parsed.args];
    if (args[0] === 'player' && args[2]) {
      if (!names[args[1]]) throw new Error(`no display name for ${args[1]}`);
      shown.set(args[2], names[args[1]]);
      args[2] = names[args[1]];
    } else if (args[0] === 'win') {
      if (!shown.has(args[1])) throw new Error(`winner ${args[1]} is not a player`);
      args[1] = shown.get(args[1]);
    }
    const text = parsed.kwArgs.silent ? '' : formatter.formatText(args, parsed.kwArgs);
    battle.add(args, parsed.kwArgs);
    return plain(text);
  });
}

const out = obj => process.stdout.write(JSON.stringify(obj) + '\n');
createInterface({input: process.stdin}).on('line', line => {
  if (!line.trim()) return;
  const {id, protocol, names} = JSON.parse(line);
  try {
    out({id, narration: narrate(protocol, names)});
  } catch (err) {
    out({id, error: String(err?.stack || err)});
  }
});
