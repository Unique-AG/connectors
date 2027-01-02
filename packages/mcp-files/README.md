# mcp-files

How a Python MCP server receives a file from Unique. The file's bytes never pass through the model or
the MCP request: node-chat sends the file's metadata as the tool argument and a short-lived link in the
request `_meta`, and the server reads the bytes from node-ingestion.

```python
mcp.add_extension(FilesExtension(stream_url))


@mcp.tool
async def attach(
    file: Annotated[
        FileInput,
        Field(json_schema_extra=file_schema(max_size=50_000_000, accept=(".pdf", "image/*"))),
    ],
) -> str:
    async with fetch_file(file) as path:
        ...
```

- `FilesExtension` checks each file argument before the tool runs: present, not empty, small enough, an
  accepted type, and with a link to exactly `stream_url`. A refused file is an error result the model
  can read, and the tool does not run.
- `fetch_file` downloads to disk, checks the size and the digest when there is one, and deletes the
  file when the block ends. Its `FileTransferError` is a `ToolError`, so let it pass through.
- The accepted type is checked by file name and media type. The content is not inspected.
- A file without a name passes a list that has extensions, so the tool must check the final name itself.

The request `_meta`:

```json
{ "unique.app/files": { "uploads": [{ "fileId": "file-1", "url": "<stream_url>?key=...", "headers": { "If-Match": "..." } }] } }
```

Any client can send this, so only the key and `If-Match` are taken from it.

httpx logs the full link, key included, at INFO, so set up logging with `mcp-observability`.
