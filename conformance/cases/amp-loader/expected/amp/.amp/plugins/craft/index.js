import { existsSync } from 'node:fs';
import { loadInstructions } from './hooks/load.mjs';

export const description = "Plan, critique, and scope a change.";

export default async function (amp) {
  // Read required context before registering anything; a missing payload fails loading.
  const instructions = loadInstructions(new URL('.', import.meta.url), [
  "instructions/style.md"
]);
  const scriptedSkills = new Set();
  for (const path of [
  "skills/plan"
]) {
    await amp.registerSkill({ path });
    if (existsSync(new URL(path + '/scripts/', import.meta.url))) {
      scriptedSkills.add("craft:" + path.slice('skills/'.length));
    }
  }
  amp.on('agent.start', () => instructions.length === 0 ? undefined : ({
    message: { content: instructions.join('\n\n'), display: false },
  }));
  if (scriptedSkills.size === 0) return;
  const guidance = "Run bundled scripts through the interpreter named in their shebang.";
  amp.on('tool.result', ({ tool, input, status, output }) => {
    if (tool !== 'skill' || status !== 'done' || !scriptedSkills.has(input?.name)
      || !Array.isArray(output?.content) || output.content.some(part => part?.text === guidance)) return;
    return { status, output: { ...output, content: [...output.content, { type: 'text', text: guidance }] } };
  });
}
