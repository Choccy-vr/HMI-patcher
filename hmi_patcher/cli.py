"""Turn a TJC / Nextion .HMI project into text files, and the edited text back into an HMI.

    hmi-patcher unpack screen.HMI -o screen --resources
    (edit the files in screen/)
    hmi-patcher pack screen -o screen_new.HMI

The TJC editor is then only needed to compile the new HMI to a TFT.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import __version__
from .hmi_file import HmiError, HmiFile, Page
from .page_text import (TYPE_NAMES, Schema, code_to_text, is_string, page_to_text,
                        string_to_text, text_to_code, text_to_page, text_to_value)
from .picture import make_picture, picture_size, picture_source

PROJECT_FILE = "project.json"
PROGRAM_FILE = "Program.s.txt"
PAGE_FILE = re.compile(r"(\d+)(?:_.*)?\.txt")
RESOURCE_NAMES = {"i": "picture", "zi": "font"}
RESOURCE_FILE = re.compile(r"([a-z]+)_(\d+)\.([A-Za-z0-9]+)")
PROJECT_VERSION = 2     # 1 numbered the pages differently
PICTURE_ATTRIBUTE = re.compile(r"(pic|picc|bpic|ppic)\d*")


def load(path):
    try:
        return HmiFile(Path(path).read_bytes())
    except HmiError as error:
        raise HmiError(f"{path}: {error}") from None


def page_name(page, codec):
    return page.components[0].attrs["objname"].rstrip(b"\0").decode(codec, "replace")


def program_to_text(raw, codec):
    return "\n".join(code_to_text(line, codec) for line in raw.split(b"\r\n"))


def text_to_program(text, codec):
    return b"\r\n".join(text_to_code(line, codec) for line in text.split("\n"))


def read_text(path):
    try:
        return path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise HmiError(f"{path} is not saved as UTF-8") from None


def write_text(path, text):
    path.write_bytes(text.encode("utf-8"))


def save(hmi, output, base):
    """Write the result, after reading it back to make sure it is a sound HMI file."""
    output = Path(output)
    if output.exists() and output.samefile(base):
        raise HmiError("the output would overwrite the original HMI; choose another name")
    problems = HmiFile(hmi.data).problems()
    if problems:
        raise HmiError("the result is damaged, nothing was written: " + "; ".join(problems))
    partial = output.with_name(output.name + ".partial")
    partial.write_bytes(hmi.data)
    partial.replace(output)
    print(f"Wrote {output}")


def report_changes(old, new, hmi):
    """Warn about changes that break things outside the edited page."""
    before = {component.attrs["objname"]: component.attrs for component in old.components}
    page = page_name(new, hmi.codec)
    for component in new.components:
        attrs = component.attrs
        name = attrs["objname"].decode(hmi.codec, "replace")
        previous = before.get(attrs["objname"], {})
        if previous and previous["id"] != attrs["id"]:
            print(f"  note: the id of {page}.{name} changed from {previous['id'][0]} to "
                  f"{attrs['id'][0]}; touch events and b[n] use this number")
        for key, value in attrs.items():
            number = int.from_bytes(value, "little")
            if value == previous.get(key):
                continue
            if PICTURE_ATTRIBUTE.fullmatch(key) and number != 0xFFFF \
                    and number >= len(hmi.listed("i")):
                print(f"  warning: {page}.{name}.{key} uses picture {number}, which does not exist")
            if key == "font" and number >= len(hmi.listed("zi")):
                print(f"  warning: {page}.{name}.font uses font {number}, which does not exist")


# --- commands ----------------------------------------------------------------------

def unpack(args):
    source, folder = Path(args.hmi), Path(args.output or Path(args.hmi).with_suffix(""))
    hmi = load(source)
    problems = hmi.problems()
    if problems:
        raise HmiError(f"{source} is damaged: " + "; ".join(problems))
    if folder.exists() and any(folder.iterdir()):
        if not (folder / PROJECT_FILE).is_file():
            raise HmiError(f"{folder} is not empty and was not made by this tool")
        if not args.force:
            raise HmiError(f"{folder} already exists; --force overwrites the files in it")

    codec = hmi.codec
    pages, entries = hmi.pages(), hmi.listed("pa")
    schema, texts = Schema(pages), {}
    for number, page in enumerate(pages):
        name = page_name(page, codec)
        text = page_to_text(page, codec)
        # Never hand out text that would not turn back into exactly the same page.
        if text_to_page(text, page.header, schema, codec).to_bytes() != hmi.read(entries[number]):
            raise HmiError(f"page {number} ({name}) uses something this tool does not understand")
        texts[f"{number:03d}_{re.sub(r'[^A-Za-z0-9_-]', '_', name)}.txt"] = text
    program = program_to_text(hmi.read("Program.s"), codec) if "Program.s" in hmi.entries else None
    if program is not None and text_to_program(program, codec) != hmi.read("Program.s"):
        raise HmiError("Program.s uses something this tool does not understand")

    (folder / "pages").mkdir(parents=True, exist_ok=True)
    for old in (folder / "pages").glob("*.txt"):
        old.unlink()
    for name, text in texts.items():
        write_text(folder / "pages" / name, text)
    if program is not None:
        write_text(folder / PROGRAM_FILE, program)
    try:
        base = Path(os.path.relpath(source.resolve(), folder.resolve())).as_posix()
    except ValueError:      # another drive
        base = source.resolve().as_posix()
    write_text(folder / PROJECT_FILE, json.dumps(
        {"version": PROJECT_VERSION, "base": base, "base_sha256": hashlib.sha256(hmi.data).hexdigest()}, indent=2) + "\n")
    print(f"Unpacked {len(texts)} pages to {folder}")
    # An old export must not stay behind: pack would take it for edited pictures.
    if args.resources or (folder / "resources").exists():
        export_resources(hmi, folder / "resources")


def resource_files(hmi):
    """Yield (kind, id, entry name, file name, contents) for pictures, fonts and media."""
    for kind in sorted({name.rpartition(".")[2] for name in hmi.listed()} - {"pa"}):
        for number, name in enumerate(hmi.listed(kind)):
            extension = kind
            if kind != "i":
                blob = hmi.read(name)
            elif name + "s" in hmi.entries:
                extension, blob = picture_source(hmi.read(name + "s"))
            else:
                continue
            yield kind, number, name, f"{RESOURCE_NAMES.get(kind, kind)}_{number}.{extension}", blob


def export_resources(hmi, folder):
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        if RESOURCE_FILE.fullmatch(old.name):
            old.unlink()
    count = 0
    for _, _, _, file_name, blob in resource_files(hmi):
        (folder / file_name).write_bytes(blob)
        count += 1
    print(f"Exported {count} pictures, fonts and media files to {folder}")


def pack_pictures(hmi, folder):
    """Store the PNG files in resources/ that were changed. Returns how many there were."""
    if not folder.is_dir():
        return 0
    found = {path.name: path for path in folder.iterdir() if RESOURCE_FILE.fullmatch(path.name)}
    changed = 0
    for kind, number, name, file_name, blob in list(resource_files(hmi)):
        original, path = found.pop(file_name, None), None
        if original and original.read_bytes() != blob:
            path = original
        if kind != "i":
            if path:
                raise HmiError(f"{path} was changed, but only pictures can be packed")
            continue
        path = found.pop(f"picture_{number}.png", None) or path    # replaces a JPG
        if not path:
            continue
        if path.suffix != ".png":
            raise HmiError(f"{path} was changed, but only PNG files can be packed; "
                           f"save it as picture_{number}.png instead")
        try:
            display, source = make_picture(path.read_bytes())
        except HmiError as error:
            raise HmiError(f"{path}: {error}") from None
        before, after = picture_size(hmi.read(name)), picture_size(display)
        print(f"Changed picture {number}")
        if before != after:
            print(f"  warning: its size changed from {before[0]}x{before[1]} to "
                  f"{after[0]}x{after[1]}; components that use it may need other settings")
        hmi.replace(name, display)
        hmi.replace(name + "s", source)
        changed += 1
    if found:
        raise HmiError(f"{sorted(found.values())[0]} does not belong to an existing picture; "
                       "new pictures must be added with the editor")
    return changed


def pack(args):
    folder = Path(args.folder)
    try:
        project = json.loads(read_text(folder / PROJECT_FILE))
        base, checksum = folder / project["base"], project["base_sha256"]
        version = project.get("version")
    except (FileNotFoundError, KeyError, ValueError):
        raise HmiError(f"{folder} has no usable {PROJECT_FILE}; is it an unpacked HMI?") from None
    if version != PROJECT_VERSION:
        raise HmiError(f"{folder} was made by a different version of this tool; unpack it again")
    base = Path(args.base) if args.base else base
    if not base.is_file():
        raise HmiError(f"the original HMI is not at {base}; say where it is with --base")
    hmi = load(base)
    if hashlib.sha256(hmi.data).hexdigest() != checksum:
        raise HmiError(f"{base} is not the file this text came from (it may have been saved in "
                       "the editor since); unpack it again and redo the edits")

    codec, files = hmi.codec, {}
    for path in sorted((folder / "pages").glob("*.txt")):
        match = PAGE_FILE.fullmatch(path.name)
        if not match:
            raise HmiError(f"{path}: the name must start with the page number, like 000_boot.txt")
        if int(match[1]) in files:
            raise HmiError(f"{path} and {files[int(match[1])].name} are both page {int(match[1])}")
        files[int(match[1])] = path
    originals, entries = dict(enumerate(hmi.pages())), hmi.listed("pa")
    missing = sorted(set(originals) - set(files))
    if missing:
        raise HmiError(f"there is no text file for page {missing[0]}; pages cannot be removed, "
                       "because that would renumber the others")
    if sorted(files) != list(range(len(files))):
        raise HmiError(f"new pages must be numbered from {len(originals)} without gaps")

    schema, names, changed = Schema(originals.values()), {}, 0
    for number, path in sorted(files.items()):
        old = originals.get(number)
        header = old.header if old else originals[0].new_header()
        try:
            page = text_to_page(read_text(path), header, schema, codec)
        except HmiError as error:
            raise HmiError(f"{path}: {error}") from None
        name = page_name(page, codec)
        if name in names:
            raise HmiError(f"{path}: page {names[name]} is already called {name}")
        names[name] = number
        blob = page.to_bytes()
        if old and blob == hmi.read(entries[number]):
            continue
        changed += 1
        print(f"{'Changed' if old else 'Added'} page {number} ({name})")
        report_changes(old or Page(b"", []), page, hmi)
        if old:
            hmi.replace(entries[number], blob)
        else:
            hmi.add_page(blob)

    program = folder / PROGRAM_FILE
    if program.is_file():
        try:
            blob = text_to_program(read_text(program), codec)
        except UnicodeEncodeError as error:
            raise HmiError(f"{program}: {error}") from None
        if "Program.s" not in hmi.entries or blob != hmi.read("Program.s"):
            hmi.replace("Program.s", blob)
            changed += 1
            print("Changed Program.s")
    pictures = pack_pictures(hmi, folder / "resources")
    changed += pictures
    if not changed:
        print("Nothing was changed; the result is a copy of the original")
    save(hmi, args.output or folder.with_name(folder.name + "_new.HMI"), base)
    if pictures:
        print("Open it in the editor and check the pictures there before compiling: the editor "
              "converts them for the display")


def patch(args):
    hmi = load(args.hmi)
    codec = hmi.codec
    pages, originals = hmi.pages(), hmi.pages()
    schema = Schema(pages)
    numbers = {page_name(page, codec): number for number, page in enumerate(pages)}
    changed = set()
    for change in args.set:
        match = re.fullmatch(r"([^.=]+)\.([^.=]+)\.(\w+)=(.*)", change, re.DOTALL)
        if not match:
            raise HmiError(f"expected page.component.attribute=value, got {change}")
        where, name, key, text = match.groups()
        number = numbers.get(where, int(where) if where.isdigit() else -1)
        if not 0 <= number < len(pages):
            raise HmiError(f"there is no page {where}")
        attrs = next((component.attrs for component in pages[number].components
                      if component.attrs["objname"] == name.encode(codec)), None)
        if attrs is None:
            raise HmiError(f"page {where} has no component {name}")
        if key not in attrs or key in ("type", "id"):
            raise HmiError(f"{name} has no attribute {key} that can be set")
        kind = attrs["type"][0]
        if is_string(kind, key) and not (len(text) > 1 and text[0] == text[-1] == '"'):
            text = string_to_text(text.encode("utf-8"), "utf-8")   # shells remove the quotes
        try:
            value = text_to_value(kind, key, text, len(attrs[key]), codec)
        except UnicodeEncodeError as error:
            raise HmiError(f"{change}: {error}") from None
        attrs[key] = value
        if key in "xywh":
            attrs.pop("endx", None)
            attrs.pop("endy", None)
        changed.add(number)
    for number in sorted(changed):
        # Going through the text applies the same checks as pack.
        page = text_to_page(page_to_text(pages[number], codec), pages[number].header, schema, codec)
        report_changes(originals[number], page, hmi)
        hmi.replace(hmi.listed("pa")[number], page.to_bytes())
    save(hmi, args.output, args.hmi)


def check(args):
    hmi = load(args.hmi)
    problems = hmi.problems()
    pages = hmi.pages()
    for number, page in enumerate(pages):
        print(f"{number:4} {page_name(page, hmi.codec):16} {len(page.components):3} components")
    unknown = sorted({component.type for page in pages
                      for component in page.components} - set(TYPE_NAMES))
    if unknown:
        print("Component types without a known name:", ", ".join(f"Type{n}" for n in unknown))
    if problems:
        raise HmiError(f"{args.hmi} is damaged: " + "; ".join(problems))
    print("All checksums are correct")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="hmi-patcher", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(required=True, metavar="command")

    command = commands.add_parser("unpack", help="write an HMI file as text files")
    command.add_argument("hmi")
    command.add_argument("-o", "--output", help="folder to create (default: the HMI's name)")
    command.add_argument("--resources", action="store_true",
                         help="also export pictures (which can be replaced), fonts and media")
    command.add_argument("--force", action="store_true",
                         help="overwrite the files of an earlier unpack")
    command.set_defaults(run=unpack)

    command = commands.add_parser("pack", help="make an HMI file from edited text files")
    command.add_argument("folder")
    command.add_argument("-o", "--output", help="HMI to write (default: <folder>_new.HMI)")
    command.add_argument("--base", help="the original HMI, if it was moved since unpack")
    command.set_defaults(run=pack)

    command = commands.add_parser("patch", help="change single attributes without unpacking")
    command.add_argument("hmi")
    command.add_argument("--set", action="append", required=True,
                         metavar="PAGE.COMPONENT.ATTRIBUTE=VALUE", help="can be repeated")
    command.add_argument("-o", "--output", required=True, help="HMI to write")
    command.set_defaults(run=patch)

    command = commands.add_parser("check", help="list the pages and verify all checksums")
    command.add_argument("hmi")
    command.set_defaults(run=check)

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    try:
        args.run(args)
    except (HmiError, OSError) as error:
        sys.exit(f"Error: {error}")
