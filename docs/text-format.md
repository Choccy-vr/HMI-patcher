# The text files

## Pages

`pages/000_boot.txt` is page 0. Only the number in the file name counts. The page's name is in the
first line of the file.

```
Page boot  // id 0
    Attributes
        bco      : 65535  // #FFFFFF
        pic      : 2
    Events
        Preinitialize Event
            printh 91
            init_wait=0

Timer tm2  // id 1
    Attributes
        tim      : 80
        en       : 1
    Events
        Timer Event
            va1.val=va1.val+1
```

The page itself comes first, followed by its components in drawing order.

**Indentation** has a meaning, and must be spaces:

| Spaces | Line |
| --- | --- |
| 0 | A component: its type and name |
| 4 | `Attributes` or `Events` |
| 8 | An attribute, or the name of an event |
| 12 | Code. Everything after these 12 spaces is kept exactly, including further indentation |

One blank line separates components. Blank lines inside code are kept.

Comments (`//`) after a component or an attribute are only information, and are ignored. In code
they are part of the code.

### Attributes

Attributes have the names used in code, so `p0.pic=5` changes what `pic` sets here.

| Value | How to write it |
| --- | --- |
| Number | `10`, `-5` or `0x1F` |
| Color (`bco`, `pco`, ...) | A number, or `#RRGGBB`. The display has fewer colors, so this is rounded down |
| Text (`txt`, ...) | In quotes: `"Hello"`. Inside, write `\"` for a quote, `\\` for a backslash and `\r\n` for a line break |
| Other data | `hex(00ff12)`; the length must stay the same |

`endx` and `endy` are not shown. They follow from `x`, `y`, `w` and `h`.

Each attribute that a component has must be present, so do not delete lines. Events without code
are left out; add the event's name and code to use one.

### Events

`Preinitialize Event`, `Postinitialize Event`, `Page Exit Event`, `Touch Press Event`,
`Touch Release Event`, `Touch Move Event`, `Timer Event`, `Play Complete Event`

## Adding, removing and renaming

- **Add a component:** copy the block of a component of the same type and give it a new name of
  at most 14 characters. The type must already be used somewhere in the project.
- **Remove a component:** delete its block.
- **Component ids** are positions on the page. Touch events sent to the printer or controller, and
  `b[n]` in code, use them. Adding or removing in the middle of a page changes the ids after it,
  so add components at the end. `pack` lists ids that changed.
- **Add a page:** create a file with the next free number, such as `146_mypage.txt`. The easiest way is
  to copy another page and change the name in its first line.
- **Rename:** change the name in the block's first line. Code that uses the old name is not updated.

## Program.s.txt

The code that runs at power-on, without any indentation rules.

## Unusual characters

The files are UTF-8, also when the project uses another encoding. A byte that is not valid in the
project's encoding is shown as `⟦E4⟧` in code and as `\xE4` in quoted text. It is stored as that byte
again.
