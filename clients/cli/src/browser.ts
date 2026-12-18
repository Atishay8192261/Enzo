/** The program that opens `target` (a link or a file) on `platform`, or null when `target`
 *  could be read as one of the program's options. On Windows the link goes to
 *  `rundll32 url.dll,FileProtocolHandler`, never through `cmd /c start`: cmd would read `&`, `|`
 *  or `^` in a link as more commands. */
export function browserCommand(platform: string, target: string): string[] | null {
  if (target.startsWith("-") || target.includes("\0")) return null;
  if (platform === "darwin") return ["open", target];
  if (platform === "win32") return ["rundll32", "url.dll,FileProtocolHandler", target];
  return ["xdg-open", target];
}

/** Open a link in the user's default browser. Best effort: callers always show the link too. */
export async function openInBrowser(url: string): Promise<void> {
  const command = browserCommand(process.platform, url);
  if (command === null) throw new Error("that link can't be opened safely");
  const child = Bun.spawn(command, { stdin: "ignore", stdout: "ignore", stderr: "ignore" });
  const code = await child.exited;
  if (code !== 0) throw new Error(`${command[0]} exited with ${code}`);
}
