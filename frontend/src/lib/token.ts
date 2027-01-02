/** El token del enlace de confirmación viaja tras el #, que el navegador no envía al servidor. */
export function leerToken(hash: string): string | null {
  return hash.replace(/^#/, "").trim() || null;
}
