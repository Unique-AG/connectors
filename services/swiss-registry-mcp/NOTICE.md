# Notice

Parts of this MCP are ported from
[`mcp-server-zefix`](https://github.com/johnphilipp/mcp-server-zefix) 0.4.0, under the MIT
License below. The code is rewritten. What follows it closely:

- `contexts/companies/search_companies.py`: the table of register offices by canton, with the
  two Valais offices it lacked added.
- `contexts/companies/lookup.py`: finding a company by UID or CH-ID with a search, then reading
  its detail by EHRA-ID.
- `upstream/`: the routes and request fields of the public Zefix API.
- `contexts/companies/models.py`: reading Zefix's statuses as English words.

---

MIT License

Copyright (c) 2026 Philipp John

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
