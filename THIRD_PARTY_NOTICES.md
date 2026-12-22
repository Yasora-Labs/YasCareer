# Third-Party Notices

YasCareer is developed independently by Yasora Labs (`MIT` license). During architecture evaluation (`docs/ADR-001-foundation.md`), the following open-source projects were audited as architectural references:

- **Gsync/jobsync** — MIT License (audited at `f51ca8ba2872782fe5618f74fb2bdc2c73674ace`)
- **applypack/applypack** — MIT License (audited at `b6c6e7de0282bdd6801d2b624f3cb77e7efb825f`)
- **h4ckf0r0day/obscura** — Apache-2.0 License (audited at `0f9348591242e319a7c08f20ac58f96d58a403dc`)

UI design follows the **Unslop** craft methodology (CC-BY-4.0, Damir Sokolovsky, `@heydamir`) and Yasora Labs' jasmine Glass UI tokens.

Runtime Python dependencies (`fastapi`, `uvicorn`, `pydantic`, `httpx`, `pypdf`, `python-multipart`) are declared in `pyproject.toml` and resolved via `uv.lock`.
