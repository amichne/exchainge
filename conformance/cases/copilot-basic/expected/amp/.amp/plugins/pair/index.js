import { readFileSync } from 'node:fs';

export const description = "Hand work between a driver and a navigator.";

export default async function (amp) {
  // Read required context before registering anything; a missing payload fails loading.
  const instructions = []
    .map(path => readFileSync(new URL(path, import.meta.url), 'utf8').trim());
  for (const path of [
  "skills/handoff"
]) {
    await amp.registerSkill({ path });
  }
  amp.on('agent.start', () => instructions.length === 0 ? undefined : ({
    message: { content: instructions.join('\n\n'), display: false },
  }));
}
