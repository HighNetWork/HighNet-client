# TUI input coverage

Screen-level key routing is centralized in `src/model.ts` (`routeTuiInput`) and exercised by the screen matrix in `src/model.test.ts`. Dashboard control clicks are exercised by `src/dashboard.test.ts`.

| Screen | Keyboard coverage |
| --- | --- |
| Boot | `Esc` closes; `Ctrl+V` changes language. |
| Node setup | `↑/↓` changes selected field and reveals its card; `←/→` adjusts ranges; `Enter` activates; `Ctrl+G/A/D/L/S/V` toggles GPU, toggles autostart, opens GPU details/logs/status, and changes language; `Esc` closes. |
| VM status | `↑/↓` scroll and focus Stop; `Enter` or `Ctrl+X` opens stop confirmation when running; `Ctrl+B/D/L/O/V` returns to setup, opens GPU details/logs/device link, and changes language; paging and `Esc` are covered. |
| GPU preflight | `←/→` and `1/2` change tabs; `↑/↓` and page keys scroll; `Ctrl+G/B/V` toggles GPU, returns, and changes language; `Esc` closes. |
| GPU status | `←/→` and `1/2` change tabs; `↑/↓` and page keys scroll; `Ctrl+B/L/V` returns, opens logs, and changes language; `Esc` closes. |
| Startup pipeline | `Ctrl+L` opens logs, `Ctrl+S` opens live status, `Ctrl+V` changes language, and `Esc` closes. |
| Startup failed | `Ctrl+L` opens logs, `Ctrl+S` checks status, `Ctrl+B` returns to setup, `Ctrl+V` changes language, and `Esc` closes. |
| Logs | `↑/↓`, `PgUp/PgDn`, `Home/End`, `Ctrl+B`, `Ctrl+V`, and `Esc` route to scroll, back, language, and close actions. |
| Stop confirmation | `Enter`/`Ctrl+Y` confirms; `Ctrl+B`/`Ctrl+N` cancels; `Ctrl+V` changes language; `Esc` closes TUI without stopping the VM. Mouse confirm/cancel controls are available. |
| Session conflict | `Ctrl+V` changes language; `Esc` closes. |
| Startup error | `Ctrl+V` changes language; `Esc` closes. |

Mouse coverage includes setup toggles/actions, VM Stop, confirmation actions, and GPU tab switching. Scroll boxes retain mouse-wheel support.
