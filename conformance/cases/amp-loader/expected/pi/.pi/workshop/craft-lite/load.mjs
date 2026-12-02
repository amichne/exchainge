import { readFileSync } from 'node:fs';

export function loadInstructions(base, paths) {
  return paths.map(path => readFileSync(new URL(path, base), 'utf8').trim());
}
