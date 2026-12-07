# Lyric-as-Code Kinetic Typography

A cinematic kinetic typography project that transforms song lyrics into animated TypeScript code inside a dark VS Code-inspired editor.

The lyrics are synchronized with the original audio using timestamp-based timing data. The video combines 3D camera movement, syntax highlighting, cinematic glow, floating particles, code error effects, and a terminal animation at the ending.

**Output:** `output.mp4`  
**Resolution:** 1080 × 1920 (Vertical 9:16)  
**Frame Rate:** 30 FPS  
**Audio:** Embedded AAC audio

---

## Preview

The project generates a vertical cinematic video featuring:

- Lyrics dynamically typed as TypeScript code.
- VS Code-inspired dark editor interface.
- Automatic syntax highlighting.
- 3D perspective camera movement.
- Cinematic glow and floating dust particles.
- Red error underlines and warning messages.
- Lime-green highlighting for the final lyric.
- Animated terminal panel in the ending.
- Original song audio synchronized with the animation.

## Project Structure

```text
lyric_code_video/
│
├── render.py           # Main video rendering engine
├── timing.json         # Lyrics timestamps and phrase timing
├── lyrics.txt          # Lyrics input (8 lines)
├── audio.mp3           # Original song audio
├── config.json         # Song title and visual settings
├── requirements.txt    # Python dependencies
├── README.md           # Project documentation
│
├── preview/            # Generated preview images
│
└── output.mp4          # Final rendered video
```

## Requirements

Before running the project, make sure you have:

- Python 3.x
- FFmpeg
- pip (Python package manager)

Verify FFmpeg installation:

```bash
ffmpeg -version
```

Install the required Python dependencies:

```bash
pip install -r requirements.txt
```

## Getting Started

### 1. Prepare the Lyrics

Open `lyrics.txt` and enter exactly 8 lyric lines.

Each line must contain one lyric section, following the original song order.

**Important formatting rules:**

- Lines beginning with `#` are treated as comments and ignored.
- Blank lines are ignored.
- Lines 6, 7, and 8 must each contain exactly one comma.
- The comma separates two phrases for individual timing synchronization.

Example:

```text
# Enter 8 lyric lines below

Lyric line one
Lyric line two
Lyric line three
Lyric line four
Lyric line five
First phrase, second phrase
First phrase, second phrase
First phrase, second phrase
```

### 2. Configure the Song

Open `config.json` and configure the song title and file paths.

Example:

```json
{
  "song_title": "Merry Christmas, Please Don't Call",
  "tab2": "README.md",
  "audio": "audio.mp3",
  "output": "output.mp4"
}
```

The `song_title` value determines the displayed song title.

### 3. Configure Lyrics Timing

Open `timing.json`.

Each lyric line contains:

- `start`: Starting timestamp in seconds.
- `end`: Ending timestamp in seconds.
- `phrases`: Two separate timing windows for lines 6–8.

The number of timing entries must match the number of lyric lines.

Adjust timestamps when the animation does not match the vocal performance.

### 4. Generate Preview Images

Before rendering the complete video, generate preview frames:

```bash
python render.py --preview 1,6,12.5,23,30,34
```

Preview images will be saved inside:

```text
preview/
```

Use these images to inspect camera positioning, typography, visual effects, and the ending composition.

### 5. Render the Complete Video

Once everything is ready, run:

```bash
python render.py
```

The rendering engine will generate the video frames and combine them with the original audio.

The final video will be saved as:

```text
output.mp4
```

## Advanced Rendering Options

### Render a Specific Time Range

Useful for checking synchronization or testing visual changes without rendering the entire video.

```bash
python render.py --start 20 --end 30 --out cek.mp4
```

### Configure Rendering Workers

Set the number of parallel rendering processes:

```bash
python render.py --workers 8
```

The default rendering configuration uses 16 workers.

## Automatic Lyrics-to-Code Transformation

The rendering engine automatically converts the lyrics into TypeScript-style code.

### Code Generation

- The first lyric line becomes a comment (`// ...`) with pink italic styling.
- Subsequent lines become function calls.
- Function names are automatically generated from important words in each lyric.
- Original lyric text is preserved inside string literals.
- Long lyrics are automatically wrapped using string concatenation.
- Commas in lines 6–8 are transformed into function argument separators.

### Visual Effects

**Emotional Word Detection**

Selected emotional words such as `die`, `slow`, `haunted`, `alone`, and `own` receive red wavy underlines and small error messages.

The word list can be customized through:

```json
"emotional_words": [
  "die",
  "slow",
  "haunted",
  "alone",
  "own"
]
```

**Camera Movement**

The project uses a 3D perspective camera with adjustable zoom, shake, side yaw, and focus smoothing.

Camera parameters can be customized inside the camera settings section of `render.py`:

| Parameter | Description |
|---|---|
| `ZOOM_MAX` | Maximum camera zoom |
| `ZOOM_MIN` | Minimum camera zoom |
| `SHAKE` | Camera shake intensity |
| `SIDE_YAW` | Side-to-side camera rotation |
| `MOTION_BLUR` | Motion blur intensity |
| `DOF` | Depth of field intensity |
| `tau` | Camera focus smoothing |

Adjust these values to create different camera styles, from stable cinematic movement to dynamic handheld motion.

**Instrumental Gaps**

Instrumental gaps can introduce additional blank lines in the editor to maintain visual rhythm.

**Ending Animation**

The final lyric receives lime-green highlighting.

Starting around the 31-second mark, an animated terminal panel appears with:

- `bun run` command simulation.
- Warning messages.
- Error messages.
- Information messages generated from lyric content.

## Timing Adjustment

Timing synchronization is controlled through `timing.json`.

If the lyrics appear too early or too late:

1. Open `timing.json`.
2. Adjust the `start` and `end` timestamps.
3. Check the `phrases` values for lines 6–8.
4. Generate preview images again.
5. Compare the animation with the original audio.

The initial timestamps are based on audio energy analysis, so individual lyric boundaries may require manual adjustment.

## Audio Verification

The final MP4 includes the original song audio encoded as AAC.

To verify the audio and video streams:

```bash
ffprobe -v error -show_entries stream=codec_type,codec_name,duration -of default=noprint_wrappers=1 output.mp4
```

Expected output includes:

```text
codec_name=h264
codec_type=video
codec_name=aac
codec_type=audio
```

## Troubleshooting

| Problem | Solution |
|---|---|
| FFmpeg not recognized | Install FFmpeg and add it to PATH |
| Missing Python modules | Run `pip install -r requirements.txt` |
| Lyrics do not match the audio | Adjust timestamps in `timing.json` |
| Preview images are missing | Check the rendering command and terminal output |
| Camera movement is too aggressive | Adjust camera parameters in `render.py` |
| Audio is missing or not audible | Verify the AAC stream using FFprobe and test playback in another media player |

## Technologies Used

- Python
- FFmpeg
- Matplotlib
- NumPy
- TypeScript-inspired code generation
- JSON-based timing configuration

## License

This project is intended for creative experimentation and personal use.

Make sure you have the appropriate rights or permissions for any music and lyrics used in publicly distributed videos.

---

**Lyric-as-Code Kinetic Typography**

Transforming lyrics into code, one line at a time.