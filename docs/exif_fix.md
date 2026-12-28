# exif_fix.py

Create JPEG copies of an image or a directory of images, assigning a capture timestamp and GPS coordinates. Output files are written to an `out/` directory in the current working directory and named from their assigned timestamps.

## Requirements

Use Python 3 and install the required packages:

```powershell
py -m pip install Pillow piexif GPSPhoto
```

## Usage

```powershell
py .\exif_fix.py <image-or-directory> "YYYY:MM:DD HH:MM:SS" "latitude,longitude" [--time minutes]
```

For example, process the images in `photos` one minute apart:

```powershell
py .\exif_fix.py .\photos "2011:07:31 11:11:11" "22.577832,88.4007126" --time 1
```

The first image receives the supplied date and time. Each subsequent image is offset by `--time` minutes (one minute by default). Supported input extensions are `.jpg`, `.jpeg`, and `.png`; generated files are JPEGs.

## Output and data handling

The script creates copies in the output directory rather than describing an in-place metadata edit. Check the output files before replacing or sharing originals; the supplied timestamp and coordinates become embedded image metadata.
