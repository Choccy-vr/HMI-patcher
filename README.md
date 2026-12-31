# HMI-patcher

Edit TJC and Nextion display projects (`.HMI` files) as text and PNG files, without the editor.

HMI-patcher unpacks a project into one text file per page plus its pictures. You change those
with any editor, script or Git, and pack them into a new `.HMI`. The TJC editor is only needed at
the end, to compile the `.HMI` to the `.tft` file that goes on the display.

```
Text t1  // id 5
    Attributes
        x        : 10
        y        : 400
        pco      : 65535  // #FFFFFF
        txt      : "Homing, please wait"
    Events
        Touch Press Event
            page main
```

## Status

This is an early version. Keep your original files, and check the result in the editor before you
put it on a display.

- Unpacking and packing without changes gives an identical file for the three projects tried: two
  for the Elegoo Neptune 4 (TJC4827X243) and one older Nextion project.
- TJC editor 1.68.3 opens packed files and shows replaced pictures without transparency.
- Not confirmed in the editor yet: replaced transparent pictures, and edited pages and code.
- Not confirmed on a real display yet.

## Installation

You need Python 3.9 or newer. Download or clone this repository, open a terminal in its folder
and run:

```
pip install .
```

Without installing, use `python -m hmi_patcher` in this folder wherever the instructions say
`hmi-patcher`. If Windows does not find the `hmi-patcher` command, that form also works.

## Changing a project

**1. Unpack**

```
hmi-patcher unpack screen.HMI -o work/screen --resources
```

| File | Contents |
| --- | --- |
| `pages/000_boot.txt` | Page 0. The number is the page id, as in `page 0` |
| `resources/picture_2.png` | The picture that `pic=2` shows, with the same id as in the editor |
| `Program.s.txt` | The code that runs at power-on |
| `project.json` | Which HMI this came from |

Leave out `--resources` if you only want the text.

**2. Edit**

- **Pages and code:** edit the text files. [docs/text-format.md](docs/text-format.md) describes
  them, including how to add components and pages.
- **Pictures:** replace a file in `resources/` with a PNG, preferably of the same size. To replace
  a JPG such as `picture_13.jpg`, add a `picture_13.png`.

**3. Pack**

```
hmi-patcher pack work/screen -o screen_new.HMI
```

This lists what changed. If there is a mistake it names the file and line and writes nothing. The
original HMI must still be where it was, because everything you did not change is copied from it.
It is never modified. If you moved it, add `--base path/to/screen.HMI`.

**4. Compile**

Open `screen_new.HMI` in the TJC editor and check the pages you changed. Compile (编译), look for
errors in the output panel (输出), and try it in the simulator (调试). Then export the TFT file and
put it on the display in the usual way.

## Other commands

Change single values without unpacking:

```
hmi-patcher patch screen.HMI -o screen_new.HMI --set "boot.va1.txt=hello" --set "main.main.bco=#FF0000"
```

List the pages of a project and look for damage:

```
hmi-patcher check screen_new.HMI
```

## Limits

- Code is not checked. The editor does that when it compiles.
- New pictures, fonts, animations and sounds must be added with the editor.
- Pages cannot be removed, because that would renumber the others.
- After saving a project in the editor, unpack it again before you make more changes. `pack` refuses
  an HMI that is not the one the text came from. `unpack --force` overwrites an earlier unpack,
  including your edits in it.

## Troubleshooting

| Message or problem | What to do |
| --- | --- |
| `... is not the file this text came from` | The HMI was saved after unpacking. Unpack it again and redo the edits |
| `... already exists; --force overwrites the files in it` | Use another folder, or `--force` if you do not need the edits in it |
| `... is damaged: ...` | Do not use this file. Start again from the original HMI |
| `page ... uses something this tool does not understand` | Nothing is wrong with your file. Please open an issue with the editor version and display model |
| `Permission denied` | The file is open in the TJC editor. Close it there first |

## Development

The code has no dependencies. Run the tests with `python -m unittest`. They use a small artificial
project; to also test real ones, set `HMI_PATCHER_TEST_FILES` to their paths first (separated by
`;` on Windows, `:` elsewhere).

| File | Purpose |
| --- | --- |
| `hmi_patcher/hmi_file.py` | The binary format: directory, pages, checksums |
| `hmi_patcher/page_text.py` | Pages to text and back |
| `hmi_patcher/picture.py` | PNG files and picture entries |
| `hmi_patcher/cli.py` | The commands |
| [docs/hmi-format.md](docs/hmi-format.md) | What is known about the HMI format |

Please do not add vendor `.HMI` or `.tft` files to this repository.

## Credits and license

- [eseverson/nextion-hmi](https://github.com/eseverson/nextion-hmi): the page layout and checksums
- [MMMZZZZ/Nextion2Text](https://github.com/MMMZZZZ/Nextion2Text): the idea and layout of the text
  files, and the component and event names
- [UNUF/nxt-doc](https://github.com/UNUF/nxt-doc): background on the Nextion formats

[MIT License](LICENSE); see also [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). This project is not
affiliated with TJC, Nextion, ITEAD or Elegoo.
