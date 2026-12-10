/** The router matches paths case-insensitively and ignores a trailing slash, so every path check here
 *  normalises the same way. */
export function normalisePath(pathname: string): string {
  return pathname.toLowerCase().replace(/\/+$/, '') || '/'
}
