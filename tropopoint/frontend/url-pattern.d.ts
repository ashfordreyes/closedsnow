// Node 24 provides URLPattern, but TypeScript's DOM library does not declare it yet.
interface URLPatternInit { [key: string]: string | undefined; }
type URLPatternInput = string | URLPatternInit;
interface URLPatternOptions { ignoreCase?: boolean; }
declare class URLPattern {
  constructor(input?: URLPatternInput, baseURL?: string, options?: URLPatternOptions);
  test(input?: URLPatternInput, baseURL?: string): boolean;
  exec(input?: URLPatternInput, baseURL?: string): unknown;
}
