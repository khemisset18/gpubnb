export type MinerCommand = { program: string; options: string; pool: string };

const NOT_A_MINER = /^(?:@|rem\b|::|#|:|echo\b|setx?\b|cd\b|pushd\b|popd\b|pause\b|timeout\b|sleep\b|start-sleep\b|goto\b|title\b|color\b|chcp\b|exit\b|cls\b|mode\b|if\b|for\b|while\b|del\b|taskkill\b|\$|[{}()])/i;

/**
 * Reads what a pool or a miner gives: one command, or a whole .bat file. Keeps the line that starts
 * the miner, with the values the file had put aside (`set POOL=...`). `null` when there is not
 * exactly one miner.
 */
export const readCommand = (text: string): MinerCommand | null => {
  const values = new Map<string, string>();
  const lines: string[] = [];
  for (const raw of text.replace(/[ \t]*[`^][ \t]*\r?\n\s*/g, ' ').split(/\r?\n/)) {
    let line = raw.trim();
    const value = /^@?set\s+"?([a-z_]\w*)=([^"]*)"?$/i.exec(line) ?? /^\$([a-z_]\w*)\s*=\s*["']?([^"']*)["']?$/i.exec(line);
    if (value) values.set(value[1]!.toLowerCase(), value[2]!.trim());
    line = line
      .replace(/%([a-z_]\w*)%|\$([a-z_]\w*)/gi, (whole, a?: string, b?: string) => values.get((a ?? b)!.toLowerCase()) ?? whole)
      .replace(/^@(?!echo)/i, '').replace(/^start\s+(?:"[^"]*"\s+)?(?:\/\w+\s+)*/i, '').replace(/^&\s*/, '').replace(/^call\s+/i, '');
    if (line.startsWith('-') && lines.length > 0) lines[lines.length - 1] += ` ${line}`;
    else if (line && !NOT_A_MINER.test(line)) lines.push(line);
  }
  if (lines.length !== 1) return null;
  const match = /^(?:"([^"]+)"|'([^']+)'|(\S+))\s*(.*)$/.exec(lines[0]!);
  const program = (match?.[1] ?? match?.[2] ?? match?.[3] ?? '').replace(/^(?:\.?[\\/])+/, '').replaceAll('\\', '/');
  if (!match || !program) return null;
  const options = match[4] ?? '';
  const pool = /(?:([a-z][a-z0-9+]*):\/\/)?((?:[a-z0-9_-]+\.)+[a-z0-9-]+|localhost)(?::(\d{2,5}))?(?![\w.@-])/gi;
  for (const [, scheme, server, port] of options.matchAll(pool)) {
    // The miner chooses its own protocol: GPUunion only checks that this server answers.
    const known = port ?? (/^(?:https|wss)$/i.test(scheme ?? '') ? '443' : /^(?:http|ws)$/i.test(scheme ?? '') ? '80' : '');
    if (known) return { program, options, pool: `stratum+tcp://${server}:${known}` };
  }
  return { program, options, pool: '' };
};

/** The file of the folder named by the command, wherever the miner's own folder is. */
export const findProgram = (programs: string[], wanted: string): string[] => {
  const name = wanted.toLowerCase();
  const names = /\.(?:exe|ps1)$/.test(name) ? [name] : [name, `${name}.exe`];
  const exact = programs.filter((program) => names.includes(program.toLowerCase()));
  if (exact.length > 0) return exact;
  const last = names.map((entry) => entry.split('/').pop()!);
  return programs.filter((program) => last.includes(program.toLowerCase().split('/').pop()!));
};
