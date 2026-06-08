# MOTU Professional Composer to MusicXML

This is a very early public release of a standalone Python converter for saved Professional Composer document files. It reads a Professional Composer document and writes a MusicXML file that can be opened in notation programs such as MuseScore, Sibelius, Dorico, Finale, and other MusicXML-aware tools.

The converter, project, code, and assets are not affiliated in any way with MOTU. MOTU, Mark of the Unicorn, Professional Composer are registered trademarks of MOTU, Inc.

## Status

This project is useful, but still young. The converter currently handles many common score elements, including:

- notes, rests, durations, dots, tuplets, and beaming
- clefs, key signatures, time signatures, and transposition
- chord symbols, including Professional Composer tab-based chord placement
- barlines, repeats, endings, and measure repeats
- ties, slurs, articulations, dynamics, text markings, and basic page/system breaks
- titles, subtitles, composer text, headers, and footers where available

Expect rough edges. Some documents may contain notation, layout, or document settings that are not converted yet.

## Usage

Requires Python 3.10 or newer.

```sh
python3 professional_composer_to_musicxml.py "My Score" "My Score.musicxml"
```

If the output path is omitted, the converter writes beside the input file using the input name plus `.musicxml`:

```sh
python3 professional_composer_to_musicxml.py "My Score"
```

## Notes

Professional Composer documents are legacy classic Mac files. If you are moving files from an older Mac environment, make sure you are passing the document data file to this script, not a Finder alias or wrapper produced by a transfer tool.

Generated MusicXML is intended as a practical migration aid. After import, review the score in your notation program and expect to make manual corrections, especially on complex scores.

## License

MIT License. See [LICENSE](LICENSE).
