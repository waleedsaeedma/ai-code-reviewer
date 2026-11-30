// Makes the normal video (MP4) from docs/media/raw/:  node scripts/make-video.mjs
// A title card + every scene with a caption. Still moments (waiting for the AI) are cut short with
// ffmpeg's "mpdecimate" (drops frames that don't change), so the action keeps its normal speed.

import { execFileSync, spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const media = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "media");
const raw = path.join(media, "raw");
const ffmpeg = execFileSync(process.platform === "win32" ? "where" : "which", ["ffmpeg"]).toString().split(/\r?\n/)[0].trim();
const ffprobe = ffmpeg.replace(/ffmpeg(\.exe)?$/, "ffprobe$1");
const FONT = "C\\:/Windows/Fonts/segoeuib.ttf";

const SCENES = [
  ["01-install", "1 · Install Context Code Reviewer from the VS Code Marketplace"],
  ["02-api-key", "2 · Add your OpenAI key once (kept in VS Code's secret storage)"],
  ["03-review", "3 · Review your changes: security + project-patterns agents"],
  ["04-hover", "4 · Every finding: the problem, the fix, and the rule it breaks"],
  ["05-decide", "5 · Decide with the lightbulb: genuine or not a bug"],
  ["06-ask", "6 · Ask the reviewer about any finding"],
  ["07-submit", "7 · Submit: genuine bugs go to your BUGS.md checklist"],
];

function ff(args) {
  const result = spawnSync(ffmpeg, ["-y", "-loglevel", "error", ...args], { cwd: raw });
  if (result.status !== 0) throw new Error(`ffmpeg failed: ${result.stderr}`);
}
const seconds = (file) => Number(execFileSync(ffprobe, ["-v", "error", "-show_entries", "format=duration",
                                                        "-of", "csv=p=0", file], { cwd: raw }).toString());
const caption = (file) =>
  `drawtext=fontfile='${FONT}':textfile='${file}':fontsize=30:fontcolor=white:box=1:boxcolor=0x000000@0.72:` +
  `boxborderw=16:x=(w-text_w)/2:y=h-text_h-40`;

// title card (3 s)
fs.writeFileSync(path.join(raw, "title1.txt"), "Context Code Reviewer");
fs.writeFileSync(path.join(raw, "title2.txt"), "AI code review in VS Code, with context from your own repository");
ff(["-f", "lavfi", "-i", "color=c=0x1f1f1f:s=1366x768:d=3:r=30", "-vf",
    `drawtext=fontfile='${FONT}':textfile='title1.txt':fontsize=64:fontcolor=white:x=(w-text_w)/2:y=h/2-70,` +
    `drawtext=fontfile='${FONT}':textfile='title2.txt':fontsize=30:fontcolor=0x9cc4ff:x=(w-text_w)/2:y=h/2+20`,
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "seg-00.mp4"]);

// each scene: shorten still moments (keep every 4th unchanged frame = pauses 4× shorter),
// then hold the last picture 2.5 s so viewers can read the result, 30 fps, caption
const parts = ["seg-00.mp4"];
SCENES.forEach(([scene, text], index) => {
  const textFile = `caption-${index}.txt`;
  fs.writeFileSync(path.join(raw, textFile), text);
  const segment = `seg-${String(index + 1).padStart(2, "0")}.mp4`;
  ff(["-i", `${scene}.mp4`, "-vf",
      `mpdecimate=hi=768:lo=320:frac=0.33:max=3,setpts=N/15/TB,tpad=stop_mode=clone:stop_duration=2.5,` +
      `fps=30,scale=1366:768,${caption(textFile)}`,
      "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", segment]);
  console.log(`  ${scene}: ${seconds(`${scene}.mp4`).toFixed(0)} s → ${seconds(segment).toFixed(0)} s`);
  parts.push(segment);
});

fs.writeFileSync(path.join(raw, "parts.txt"), parts.map((p) => `file '${p}'`).join("\n"));
const out = path.join(media, "context-code-reviewer-demo.mp4");
ff(["-f", "concat", "-safe", "0", "-i", "parts.txt", "-c", "copy", "-movflags", "+faststart", out]);
console.log(`VIDEO: ${out}  ${(fs.statSync(out).size / 1024 / 1024).toFixed(1)} MB, ${seconds(out).toFixed(0)} s`);
