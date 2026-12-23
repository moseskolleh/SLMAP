/**
 * Cache Storage, in memory, for the tests of what is kept on the device. Keys
 * are absolute URLs and come back in the order they were stored, and what is
 * stored again goes to the end, as in a browser.
 */
export class FakeCaches {
  readonly all = new Map<string, Map<string, Response>>();

  constructor(private origin: string) {}

  open = async (name: string) => {
    if (!this.all.has(name)) this.all.set(name, new Map());
    const entries = this.all.get(name)!;
    const key = (r: string | { url: string }) =>
      new URL(typeof r === "string" ? r : r.url, this.origin).href;
    return {
      match: async (r: string | Request) => entries.get(key(r))?.clone(),
      put: async (r: string | Request, res: Response) => {
        entries.delete(key(r));
        entries.set(key(r), res);
      },
      delete: async (r: string | Request) => entries.delete(key(r)),
      keys: async () => [...entries.keys()].map((url) => ({ url })),
    };
  };

  delete = async (name: string) => this.all.delete(name);

  /** The paths kept in one cache. */
  paths = (name: string) =>
    [...(this.all.get(name)?.keys() ?? [])].map((url) => url.slice(this.origin.length));
}
