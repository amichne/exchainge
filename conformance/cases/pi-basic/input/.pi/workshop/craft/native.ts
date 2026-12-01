import { fileURLToPath } from 'node:url';
import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { register } from './hooks/pi-adapter.ts';
export default function (pi: ExtensionAPI) { register(pi, fileURLToPath(new URL('.', import.meta.url)), {
  "plugin": "craft",
  "instructions": [
    "instructions/style.md"
  ],
  "hooks": [
    {
      "name": "scope",
      "event": "UserPromptSubmit",
      "command": "python3 \"$PLUGIN_ROOT/hooks/scope.py\"",
      "timeout": 20
    }
  ]
}); }
