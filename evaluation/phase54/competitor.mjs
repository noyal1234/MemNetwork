// Load only the pinned upstream compression and search modules.
import {createInterface} from 'node:readline';
import {SearchIndex} from './search-index.ts';
import {buildSyntheticCompression} from './compress-synthetic.ts';

const index = new SearchIndex();
const entries = new Map();
for await (const line of createInterface({input: process.stdin})) {
  const request = JSON.parse(line);
  if (request.sessions) {
    const retired = new Set(request.sessions.map(s => s.supersedes));
    request.sessions.forEach((s, i) => {
      const id = String(i+1);
      const raw = {id, sessionId:id, timestamp:i, hookType:'prompt_submit',
                   userPrompt:s.user, toolOutput:s.assistant};
      const obs = s.fact ? {id, sessionId:id, title:s.fact, narrative:'',
                            type:'decision', facts:[], concepts:[], files:[]}
                         : buildSyntheticCompression(raw);
      entries.set(id, obs.narrative || obs.title);
      if (!retired.has(s.id ?? -1)) index.add(obs);
    });
    console.log(JSON.stringify([...entries.values()]));
  } else {
    console.log(JSON.stringify(index.search(request.query,5).map(r => entries.get(r.obsId))));
  }
}
