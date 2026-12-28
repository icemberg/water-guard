# Water pipes of Bangalore

Files of the Bangalore Water Supply and Sewerage Board (BWSSB), from
[OpenCity](https://data.opencity.in/dataset/bwssb-water-supply-lines-map-of-bengaluru), downloaded on
27 December 2026. The page gives the licence "Other (Public Domain)". Its source is the
[BWSSB map page](https://bwssb.karnataka.gov.in/info-2/BWSSB+GIS+MAP+Information/en).

| File | Content | Original name |
|---|---|---|
| `pipes-300mm-or-less.kmz` | 135,835 different pipes, about 10,600 km | `4f999482-f969-484e-9209-64e54fba9055.kml` |
| `pipes-over-300mm.kmz` | About 6,255 different pipes, 915 km | `f6c32921-8975-44d3-9b55-2174396e0991.kml` |
| `valves.kmz` | 48,982 valves with a diameter | `1c11262f-2cfb-424d-b4bb-a9cdd86d0c52.kml` |
| `pipes-300mm-or-less-with-diameters.pdf` | The same small pipes. The colour of a line is its diameter | `df537184-aec2-4fe6-9214-41b1ea2ae00b.pdf` |
| `pipes-over-300mm-with-diameters.pdf` | The large pipes, with numbers next to some of them | `666e5f32-26af-4014-be6a-236d93e55d28.pdf` |

A KMZ file is a zip file with the original KML inside, without changes. Google Earth and QGIS open it.

`python tools/build_areas.py bwssb` reads this folder and writes the Bangalore views of the screen.

## How good is the data?

- **Small pipes:** the PDF lines and the KML lines agree within 4 cm (median). 99.2% of the length gets
  one clear diameter.
- **Large pipes:** only "larger than 300 mm" is certain. The numbers in the PDF are about 100 m away
  from the pipes, and only 111 of 189 tested pipes agree with the valve on them. We do not use them.
- **Valves and pipes do not always agree:** 69.5% of 3,372 valves have the same size as the pipe below
  them (52.5% would agree by chance). For valves that are not 100 mm, it is 44.3% (11.2% by chance).
- **Many valves are missing:** with only these valves, a repair of one pipe in the centre would close
  356 of 413 km. So the connection check of the screen does not use them.
- **Connections are not exact:** some pipes that touch have a gap of some metres on the map. The
  connection check reads the map with gaps of 5 m and of 20 m, and it says "cannot tell" if the two
  results do not agree.
- **Not in the data:** water demand, heights, tanks, pumps, and if a valve is open or closed. So this is a
  map and not a simulation model, and water-guard gives no verdict for it.
