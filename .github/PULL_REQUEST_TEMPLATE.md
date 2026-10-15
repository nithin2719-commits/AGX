## Summary

<!-- Describe the changes introduced by this pull request and the rationale behind them. -->

## Testing

<!-- Detail the testing performed to verify these changes. -->

Commands used for verification:

```bash
python3 -m unittest discover -s tests -v
node --check web/app.js
```

## Checklist

- [ ] No secrets, API keys, or tokens are included in this pull request.
- [ ] Documentation has been updated to reflect any changes.
- [ ] Offline unit tests pass locally (`python3 -m unittest discover -s tests -v`).
- [ ] Web syntax check passes (`node --check web/app.js`).
