# Notes on the HMI format

This is what HMI-patcher relies on. The page layout and checksum algorithms come from
[nextion-hmi](https://github.com/eseverson/nextion-hmi/blob/main/findings/format-hmi.md), which has more
detail. The points under "TJC findings" were found while building this tool, with two TJC projects,
one Nextion project and TJC editor 1.68.3. All numbers are little-endian.

## File

| Offset | Contents |
| --- | --- |
| `0x000000` | Directory: entry count (u32), entries, checksum (u32) |
| `0x080000` | Copy of the directory |
| `0x6FFFF8` | `ver21234`, in newer files |
| `0x700000` | Contents of the entries. Older files start at `0x100000` |

A directory entry has 28 bytes: name (16), offset (u32), size (u32), deleted flag (u8) and three
bytes of unknown purpose.

| Entry | Contents |
| --- | --- |
| `main.HMI` | Manifest: project settings, then a list of all pages, pictures and other resources |
| `<n>.pa` | A page |
| `<n>.i`, `<n>.is` | A picture for the display, and the PNG or JPG it was made from |
| `<n>.zi` | A font |
| `<n>.gmov`, `<n>.gmovs`, `<n>.wav` | Animations and sound |
| `Program.s` | Start-up code, with CRLF line ends |

## Checksums

All use the polynomial `0x04C11DB7`, start with `0xFFFFFFFF`, and advance the CRC by 32 bits for every
value read. The directory is read as 32-bit words, followed by `ADEC`. Pages and the manifest are
read as bytes, and some header fields are then read a second time; see `page_checksum` and
`manifest_checksum` in `hmi_file.py`. Pictures and fonts have no checksum that the editor was seen to
check.

## Pages

The header has 0x38 bytes and is followed by one (offset, size, 0) record per component. Offsets count
from the end of the header.

A component is a list of chunks, each with a u32 length: `att-<n>` and `n` attributes, then
`codes<event>-<n>` and `n` lines of code for each event, then one empty chunk. An attribute is a name
padded to 16 bytes, followed by its value.

## TJC findings

**Ids are positions in the manifest.** The number in an entry name is internal. In the stock Neptune 4
project, page 0 is `4.pa` and picture 2 is `54.i`. Ids count separately for each kind of entry.

**Deleted entries have no name.** When the editor deletes an entry, it sets the flag and also clears the
first byte of the name. This matters. The editor appears to find entries by name: if a deleted entry
kept its name, the editor sometimes used that one. The file still opened without an error, but
showed old data.

**The editor rewrites all `<n>.i` entries when it opens a project.** This happens to the file itself,
without saving.

**Picture entries** have a header of 24 bytes (`.i`) or 27 bytes (`.is`):

| Offset | Contents |
| --- | --- |
| `0x00` | `0A 64 01 00` raw pixels, `0B 64 01 04` or `0B 60 01 04` compressed, `0A 64 01 01` source picture |
| `0x08` | Header size (u32) |
| `0x0C` | Width and height (u16 each) |
| `0x10` | Size of the data (u32) |
| `0x14` | `.i`: not zero if the compressed data has transparency (u32) |
| `0x18` | `.is`: `png` or `jpg` |

Raw pixels are RGB565, row by row from the top left. The compressed format is not documented. TJC
editor 1.68.3 accepts raw pixels in a project whose other pictures are compressed, and was seen to
replace them with compressed data made from the source picture. HMI-patcher therefore writes raw
pixels to `.i` and the PNG to `.is`.
