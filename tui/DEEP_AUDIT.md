# Deep TUI input audit

## Scope and method

The audit covers all 11 TUI screens: boot, setup, GPU details, GPU status details, loading, status, logs, conflict, launch failed, confirm stop, and error. The screen input router was exercised with 10 distinct key scenarios per screen (110 screen/key cases), plus targeted setup/status conditions, mouse clicks, and stop API request-contract tests. These are deterministic renderer/model/API tests, not 110 manual sessions against a real VM.

## Findings

1. **Confirm Stop showed the wrong hint on Cancel.** Both action rows were rendered with the generic `Enter` hint, implying Enter would activate either row. Fixed: only the selected row shows `Enter`; the unselected row shows `← / →`.
2. **Arrow keys did not select the confirmation action.** Fixed: left/right and up/down toggle Confirm/Cancel focus. Enter activates the focused choice; the default is Confirm. Tests verify Enter maps to the currently selected action, including Cancel.
3. **Enter-key encodings were too narrow.** The router only accepted the `enter` key name. Fixed to also accept `return` and CR/LF raw/sequence encodings; regression tests cover these forms.
4. **“Enter did not stop the VM” was not reproduced against a live VM.** The tested route now activates the selected Confirm action, and `HighNetApi.stop()` is verified to issue `POST /api/stop` with `{}`. The backend stop endpoint terminates its managed process and returns `{ok:true}`. A live stop was deliberately not issued because that would stop the user's running VM; backend/API failure on that specific machine therefore remains unverified.

## Ten scenarios per screen

Each screen was tested against the same ten input scenarios: `Esc`, `Ctrl+V`, `Ctrl+L`, `Ctrl+B`, `Enter`, `↑`, `↓`, `PgUp`, `←`, `→`. Expected actions are asserted per screen in `src/model.test.ts`; screen-specific command/condition cases are additionally covered in the existing command matrix.

| Screen | Expected behavior verified |
| --- | --- |
| Boot | close; language; other tested keys ignored |
| Setup | close/language/logs; Enter activate; up/down selection; left/right adjustment |
| GPU details | close/language/logs/back; up/down and PgUp scroll; left/right tabs |
| GPU status details | close/language/logs/back; up/down and PgUp scroll; left/right tabs |
| Loading | close/language/logs; other tested keys ignored |
| Status (VM running) | close/language/logs/back; Enter stop request; arrows/page scroll |
| Logs | close/language/logs/back; arrows/page scroll |
| Conflict | close/language/logs; other tested keys ignored |
| Launch failed | close/language/logs/back; other tested keys ignored |
| Confirm stop | close/language/logs/back; Enter selected action; arrows choose Confirm/Cancel |
| Error | close/language/logs; other tested keys ignored |

## Verification

`bun test`: 54 tests passed, 0 failed. `src/input-audit.test.ts` checks every displayed keyboard command against its expected routed action, plus Space non-activation and running/stopped conditions. Coverage also includes 110 broad screen/key scenarios, Enter event routing on every screen, OpenTUI's actual parsed `RETURN` (`name=return`, raw CR) and `LINEFEED` (`name=linefeed`, raw LF) events, confirmation focus/action tests, mouse action tests, the stop API POST contract, and an `onKey`-to-`stopVm` flow test (Enter confirms once, Enter after selecting Cancel does not stop, and backend failure is reported). OpenTUI's parsed Space event (`name=space`) does not activate Confirm Stop. `bun run build` also completed successfully.

Attempted live desktop input into a test-launched `HighNetTUI.exe`, but this non-interactive shell could not focus its window. No key was sent and the user's existing VM was not stopped. The deterministic TUI `onKey` tests cover the full keyboard-to-stop call path; physical input against the live VM remains unverified in this environment.

Rebuilt the packaged TUI with the fixes: `D:\highnet-server\dist-single\HighNetTUI.exe`, SHA-256 `ED94ED52D8CD89F9BCE17F64DF637F7F84868F3F3A288A178613B83C6B269DF6`. The standalone runtime `--version` check passed. The pre-existing VM process was left running.
