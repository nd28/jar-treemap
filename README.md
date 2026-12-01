# jar-treemap

Shows what is taking up space inside a jar file.

![a jar drawn as boxes, each box as big as the space it takes](docs/treemap.png)

## The problem

A Java build can come out at 300 MB and nobody can say why. Listing the files inside tells you
their names but not their sizes, and you can't just look at a folder because everything is packed
into one file.

This draws a picture instead. Every library bundled inside the jar gets a box, and the box is as
big as the space it uses. Click a box to look inside it.

## Getting it

It is a single Python file. You don't need to install anything else, only Python 3.

```sh
curl -O https://raw.githubusercontent.com/nd28/jar-treemap/main/jar-treemap.py
chmod +x jar-treemap.py
```

## Using it

Make a page for a jar you already have:

```sh
./jar-treemap.py app.jar
./jar-treemap.py app.jar -o /tmp/app.html --open
```

Or start a small page you can drop jars on, and use it from another computer on the same wifi:

```sh
./jar-treemap.py serve --port 8904 --open
```

Then open http://127.0.0.1:8904/ and drop a jar on it. It goes straight to the picture.

![the drop page](docs/upload.png)

To let other people on your wifi use it, start it with `--host 0.0.0.0` and give them your
computer's address instead of 127.0.0.1. The jar is read and then deleted; nothing is sent
anywhere else.

## Reading the picture

Click a box to go inside it. Click a name in the side panel to come back out, or press Esc. Hover
over a box to see its full name and how much of the whole jar it is.

![inside one of the bundled libraries](docs/drilldown.png)

Clicking a library jumps straight to what is inside it, instead of stopping on the single folder
that only exists to hold it.

## How it works

It opens the jar and reads the list of what is inside, without unpacking anything to disk. Jars
that are bundled inside the jar are opened too, so you can see inside each library.

Sizes are the real size of each file, not the smaller size it takes after being packed. A library
stored inside the jar is itself packed, so the boxes inside it are adjusted to match its packed
size. That way every box always adds up to the total of the boxes inside it, and the percentages
stay right at every level.

## Things to know

- One jar at a time.
- Very large jars work, but the page takes a moment longer to open.

## License

MIT
