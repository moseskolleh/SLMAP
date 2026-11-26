"""The scheduled workflows' operations scripts: alert.py and watchdog.py.
ROADMAP 10.1, 10.3.

A regular package, unlike pipeline/flood/, because `ops` is also a published
package name (Canonical's operator framework). A namespace package loses to
any regular `ops` installed in site-packages; this one, first on sys.path, wins.
"""
