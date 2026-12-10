# Contributing

1. Branch from `main` (`feature/<issue>-name` or `fix/<issue>-name`).
2. Set up: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt`.
3. Add tests with every change and run `pytest --cov`. Coverage should stay above 95%.
4. **New detection rule?** Add it to `rules.yaml`, add a runbook in `runbooks/`, and add a test that replays log lines which should (and shouldn't) trigger it.
5. **Log format change in the claims app?** Update `app/parser.py`/`app/classifier.py` and their tests in the same change.
6. Open a pull request with the template; merge when CI is green.
