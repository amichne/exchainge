import { loadInstructions } from './load.mjs';

export const description = "Plan a change.";

export default async function (amp) {
  // Read required context before registering anything; a missing payload fails loading.
  const instructions = loadInstructions(new URL('.', import.meta.url), []);
  for (const path of [
  "skills/plan"
]) {
    await amp.registerSkill({ path });
  }
  amp.on('agent.start', () => instructions.length === 0 ? undefined : ({
    message: { content: instructions.join('\n\n'), display: false },
  }));
}
