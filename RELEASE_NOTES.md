# AI Resource Manager 0.2.0-beta.1

Linux source beta • GPL-3.0-only

Use this beta to organize GGUF and Safetensors files, check storage requirements and download selected files from public Hugging Face repositories. The app groups numbered shards, pins the reviewed revision and checks each downloaded file against its upstream SHA-256. It never runs a model.

## Before you start

1. Compare the release archive with its published SHA-256. Extract into a fresh folder and run `sha256sum --check SHA256SUMS` there.
2. Follow the [Linux setup instructions](README.md). Python and Qt are separate dependencies.
3. Try **Hugging Face → Offline example**. For a real transfer, start small and select an empty directory. Select **Save plan** before approval if you want to verify again later.

## Known limits

- Public repositories only. Selections without upstream hashes cannot start downloads.
- The file browser reads names and sizes. It cannot verify unrelated files by scanning their names.
- Recovery is limited to one complete file and one nonempty partial file under 10,000,000 bytes combined. It needs matching evidence, a separate empty folder and new approval.
- Large transfers, other filesystems and additional Linux distributions need more testing. Keep backups and preserve interrupted transfers.

See [Testing and feedback](TESTING.md) before reporting problems. Never include private paths, signed URLs or local plan records.
