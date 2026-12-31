# AI Resource Manager

**Linux source beta · 0.2.0-beta.1 · GPL-3.0-only**

Find local model files, review public Hugging Face repositories and verify downloads before you use them. The desktop app never loads or runs a model.

![Overview with folder selection and offline starter catalog](docs/welcome.png)

[Beta release notes](RELEASE_NOTES.md) · [Testing](TESTING.md) · [Contributing](CONTRIBUTING.md)

## Start on Linux

Use a regular user account and a graphical session. You need Python 3.11 or newer and PySide6. The reference setup is Linux Mint 22.1 with X11, Python 3.13 and PySide6 6.11.0. Other Linux configurations need testing. Windows and macOS are outside this beta.

1. For a release archive, compare its SHA-256 with the published digest before extracting into a fresh directory. For a clone, start at the repository root.
2. Check the files before running anything. Stop if a check fails.

   ```sh
   sha256sum --check SHA256SUMS
   ```

3. If your Python installation already provides PySide6, skip setup. Otherwise, the following **optional online step** creates a project-local virtual environment, installs PySide6-Essentials 6.11.0 and dependencies using pip, and runs a startup check.

   ```sh
   ./setup.sh --install-qt
   ```

   Setup needs Python venv support, compatible wheels and desktop libraries. It refuses root and an existing .venv. Package downloads are separate from the application checksums. If setup fails, save the error privately and retry in a fresh extraction.

4. Run the offline checks and open the desktop.

   ```sh
   ./test.sh
   ./run.sh
   ```

## Try it without a network connection

- **Choose folder** lists GGUF and Safetensors files for this session. Filter by filename and select a group to see shard names and sizes. A complete list of names cannot establish file integrity.
- **Hugging Face → Offline example** lets you try file selection and storage estimates without fetching anything. The example cannot start a transfer.

## Download a public model

1. Choose a starter repository in **Model catalog** or enter an owner/model and revision under **Hugging Face**.
2. **Fetch metadata** sends the repository and revision to Hugging Face. This step does not download model files. Private and gated repositories are unsupported.
3. Select files and clear filters so you can review everything selected. Files without an upstream SHA-256 are preview-only. Check the size and free-space reserve.
4. Choose a new, empty directory outside the application. Review the pinned revision, filenames, destination and byte count.
5. To verify again later or try supported recovery, select **Save plan** before approving. This saves a private local reference. Changing this option clears your approval.
6. Check the approval box and click **Download now**. Transfers may contact Hugging Face delivery hosts. Keep the application open while it verifies the result.

After success, look in `completed/payload/` under the chosen directory. Each download is checked even if you leave **Save plan** off. A matching hash confirms agreement with the selected evidence. It cannot establish that a model is safe to run. Review the model's own terms before use.

## If a transfer stops

Preserve the original folder. Use **Inspect transfers** on the original destination. A saved plan alone does not establish completion. Recovery needs matching evidence, a separate empty destination and fresh approval. The current recovery workflow supports one complete file and one nonempty partial file totaling less than 10,000,000 bytes. There is no automatic resume.

## Limits and privacy

- Start with small files. Large transfers and additional distributions need independent validation. A local filesystem supporting Linux locking and no-replace rename is recommended.
- The scan skips hidden entries, links and other devices. It stops at 10,000 entries or 12 directory levels.
- Saved preferences in `~/.arm-desktop` and optional records in `~/.arm-verification` may contain local paths and repository details. Versions using the same account share these directories. Keep them private.
- To uninstall, close the application and remove only the dedicated application directory, including its optional virtual environment. Keep your model files and any references needed for later verification. Review shared settings separately.

## Feedback and roadmap

See [Testing and feedback](TESTING.md) for reproducible checks and privacy guidance. Future work may include harnesses, datasets, wishlists and reproducible benchmarks. This beta focuses on model files.

## Attribution and citation

Developed by karbader. If you use AI Resource Manager in your work, please cite the version you used. See [CITATION.cff](CITATION.cff).

## License

AI Resource Manager's original code and documentation are licensed under the [GNU General Public License, version 3 only](LICENSE) (SPDX identifier `GPL-3.0-only`). You may use, modify and redistribute them under those terms, including commercially. The program comes without warranty to the extent permitted by law. See [Third-party notices](THIRD_PARTY.md) for the separate dependencies.
