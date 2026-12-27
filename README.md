# D2RegionSwitcher
Independent community Windows utility for switching Dota 2 regional launch options and optionally coordinating Dota's local LeiGod acceleration session. Not affiliated with Valve, Dota 2, Perfect World or LeiGod.

## Full-feature 1.1.3 candidate (unsigned; not yet released)
- CN/SEA regional options and original Dota-only accelerator start/stop/resume and five-minute exit handling remain. No other game support; an idle action is armed only after the tool started the session and observed Dota running.
- Local integration is an explicitly approved per-session feature. It uses client debugging interfaces, not known supported public automation APIs. This can create an empty Steam debugging marker or start LeiGod in local debugging mode; it can also request your approval to restart Steam and use foreground screen/button recognition if the primary path is unavailable. It does not silently turn these features on at Windows login. The current candidate requires listener address, local owning process and installed-client path verification; external target addresses and redirects are rejected.
- Local debugging listeners are unauthenticated. Local ownership checks reduce accidental targeting, not all local compromise/race risks. A third-party client launch/runtime listener may remain active until that client exits normally; only this session's unmodified empty marker is removed on normal app exit. A crash can leave it behind. Do not enable debugging if you do not trust the environment. Compatibility with client versions, policies and possible anti-cheat restrictions is not guaranteed; no anti-cheat features are modified or bypassed.
- Screenshot fallback uses foreground recognition and clicks the verified local accelerator window; UI changes/overlaps can prevent success. Do not assume time stopped; verify the official client. Service restrictions including non-pausable time are respected. Use supported Steam properties and LeiGod UI when integration is unavailable. The app does not collect passwords or bypass service/payment protections.
- Login startup is optional per current Windows user; respects Windows Startup settings, without elevating automatically. GitHub link and user-initiated signed-update workflow are included; no signing identity or update server is presently configured, so checks are disabled. The current EXE is never replaced automatically.

## Build and verify
Windows x64, Python 3.13.14. In a fresh venv:
    python -m pip install --require-hashes --only-binary=:all: -r requirements.lock
    python -B -m unittest -q test_startup test_dota_watch test_local_guard updates.test_updates
    python -B main.py --rc-smoke
    python -m PyInstaller --distpath dist --workpath build D2RegionSwitcher.spec

Review CI builds and tests an unsigned binary but stores only build evidence and notices; it does not distribute the executable until licensing and release review are complete. It records source commit and hashes. No signing or release upload is configured; the workflow has not yet run on GitHub at preparation time. Offline tests exercise synthetic states and the GUI entry point; live client integration remains to be validated. Do not disable antivirus, SmartScreen, UAC, or security software to run an unsigned binary. Review signatures and source provenance before use.

## License and notice
Project-owned code is MIT (see LICENSE); other components retain their licenses. See THIRD_PARTY_NOTICES.md, licenses/, PRIVACY.md and UNINSTALL.md. The distribution compliance audit including Qt library replacement/relink rights and asset permissions is not yet complete. No release approval is implied.
