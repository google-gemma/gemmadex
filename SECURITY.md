# Security Policy

To report a security issue, please use <https://g.co/vulnz>.

We use <https://g.co/vulnz> for our intake and triage. For valid issues we will
do coordination and disclosure here on GitHub (including using a GitHub Security
Advisory when necessary).

The Google Security Team will process your report within a day, and respond
within a week (although it will depend on the severity of your report).

## Scope notes

GemmaDex is a demonstration device intended to run offline on a personal
Raspberry Pi 5. By default its local web dashboard and model server bind to
`127.0.0.1` only. If you enable LAN access, do so only on a network you trust:
the dashboard has no authentication.
