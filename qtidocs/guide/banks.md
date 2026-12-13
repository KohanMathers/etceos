---
title: Fader and direct-select banks
description: OSC fader banks and direct-select banks, with names, levels and paging.
order: 6
---

# Fader and direct-select banks

Banks give a script the same faders and buttons an Eos remote shows. Eos keeps their names, labels and levels current, and etceos tracks them.

## Fader banks

```python
faders = eos.faders.bank(1, count=10)          # /eos/fader/1/config/1/10
faders[1].level = 0.5                          # faders are numbered from 1
faders[1].fire()                               # Go
faders[1].stop()                               # Stop
print([(f.name, f.level) for f in faders])     # [('L2 (1)', 0.5), ('', 0.0), ...]

faders.page_down()                             # next page
faders.page_up()
faders.page_to(3)
print(faders.page)                             # the page Eos reports
faders.reset()
```

Bank 0 is the master fader.

To run a cue list other than the master, load it on one of these faders and use `fire()` and `stop()`. Eos has no OSC address to Go a specific list.

**Note:** `fire()` and `stop()` haven't been checked on a real Eos yet; see [Eos behaviour notes](/reference/eos-behaviour).

## Direct-select banks

```python
ds = eos.direct_selects.bank(1, "group", count=20)   # eos.ds is the same collection
ds[2].press()
print(ds[2].label, ds[2].target)                     # 'Front [1]' '10'
print(ds.label)                                      # 'Groups [1]'

ds.page_down()
ds.page_to(2)
print(ds.page)
```

**Targets:** `chan`, `group`, `ip`, `fp`, `cp`, `bp`, `preset`, `macro`, `sub`, `fx`, `snap`, `curve`, `ms`, `pixmap` and `scene`. Pass `flexi=True` for flexi mode, which shows only targets that exist.

## Paging

Eos stops at the last page that holds targets. With only groups 1 to 15 recorded and 10 buttons per page, paging past page 2 stays on page 2.

That's why `bank.page` is the page **Eos reports**, read from the bank label (`Groups [2]`), not the page you asked for.

| Method | Sends |
| --- | --- |
| `page_down(n=1)` / `page_up(n=1)` | `/eos/ds/<bank>/page/<±n>` (or `/eos/fader/...`) |
| `page_to(page)` | The bank setup again, with the new page |

## Events

Bank updates arrive as `fader`, `fader.bank`, `ds` and `ds.bank` events, if you'd rather react than poll:

```python
@eos.on("ds")
def button(ev):
    print(ev.bank, ev.button, ev.label, ev.target)
```
