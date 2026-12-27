const paths = {
  chart:'M3 3v16a2 2 0 002 2h16M8 16v-4m5 4V5m5 11V9',
  memory:'M5 3h12a2 2 0 0 1 2 2v16H6a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2ZM3 18a3 3 0 0 1 3-3h13M8 3v8l3-2 3 2V3',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  chat:'M6 4h12a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3H9l-6 3V7a3 3 0 0 1 3-3ZM8 10h8M8 14h5',
  bot:'M8 5h8a5 5 0 0 1 5 5v5a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5v-5a5 5 0 0 1 5-5Zm4 0V2M8.5 11v3m7-3v3M1 11v3m22-3v3',
  settings:'M3 6h3m5 0h10M3 18h9m5 0h4M11 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm6 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  menu:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm4 1v14',
  laptop:'M4 17V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v11M2 17h20l-2 3H4Z',
  right:'m9 6 6 6-6 6', left:'m15 6-6 6 6 6', arrow:'M4 12h16m-6-6 6 6-6 6',
  plus:'M5 12h14M12 5v14',minus:'M5 12h14',close:'m6 6 12 12M6 18 18 6',
  help:'M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 4.7 2.5c-1 .6-1.7 1-1.7 2.2M12 17h.01',
  moon:'M20.8 14.1A9.1 9.1 0 0 1 9.9 3.2a9.1 9.1 0 1 0 10.9 10.9Z',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5',
  speaker:'M7 2h10a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3V5a3 3 0 0 1 3-3Zm5 4h.01M16 14a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  clock:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM12 6.5V12l3 2',
  refresh:'M3 10a9 9 0 0 1 15-4l2.5 3M21 4v5h-5M21 14a9 9 0 0 1-15 4l-2.5-3M3 20v-5h5',
  pause:'M8 5v14M16 5v14',play:'M7 4v16l13-8Z',
  mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 10v2a7 7 0 0 0 14 0v-2M12 19v3',
  check:'m4 12 5 5L20 6',
  success:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM8 12l3 3 5-6',
  spark:'m14 2-11 12h8l-1 8 11-13h-8Z',
  keyboard:'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M9 15.5h6',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  edit:'m15 5 4 4M4 20l5-1L21 7a2 2 0 0 0 0-3l-1-1a2 2 0 0 0-3 0L5 15Z',
  trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  copy:'M9 9h12v12H9zM15 6V3H3v12h3',
  send:'m21 3-7 18-3-8-8-3ZM11 13 21 3',
  sound:'M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4',
  lock:'M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2Zm1 0V7a5 5 0 0 1 10 0v3m-5 5v2',
  bulb:'M9 21h6m-6-4c0-3-4-4-4-8a7 7 0 0 1 14 0c0 4-4 5-4 8z',
  day:'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM8 3v4m8-4v4M3 10h18',
};
export function icon(name, size=18) {
  return `<svg class="ico" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}
export function logo(model) {
  const name = model.toLowerCase();
  if(name.includes("deepseek")) return `<span class="logo deep"><svg viewBox="0 0 36 32" fill="currentColor"><path d="M2 11C3 1 13 2 21 12c3 4 5 4 7-1-2-2-2-4-2-6 2 0 4 1 5 3 1-2 3-2 5-2-1 4-2 6-5 7-1 9-6 14-14 14C8 27 1 20 2 11Z"/><path d="M4 13q4-10 13 0l8 8c-3 2-8-1-11-4 0 3 2 6 5 7Q7 23 4 13" fill="var(--surface)"/><circle cx="10" cy="13" r="1.15"/></svg></span>`;
  if(name.includes("gpt")) return `<span class="logo gpt"><svg viewBox="0 0 34 34" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="2.2">${Array.from({length:6},(_,i)=>`<path transform="rotate(${i*60} 17 17)" d="M12 20V9.5l8.4-4.8a7.1 7.1 0 0 1 10.4 7.5"/>`).join("")}</svg></span>`;
  return `<span class="logo generic">${icon("bot",24)}</span>`;
}
