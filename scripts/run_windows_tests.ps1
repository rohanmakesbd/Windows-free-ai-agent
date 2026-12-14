# Compatibility shim. The full validation runner replaced this script.
#
# Old invocation kept working for anyone with it in their notes; all logic now lives in
# Run-WindowsValidation.ps1, which reports every check separately and writes a JSON/Markdown
# evidence file.
& (Join-Path $PSScriptRoot 'Run-WindowsValidation.ps1') @args
exit $LASTEXITCODE
