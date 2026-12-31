# Testing and feedback

Run `./test.sh` from the project root after checking the package and installing Qt. The tests use temporary data. A synthetic byte stream exercises approval, changed destinations, refusal to overwrite, verification records and partial recovery. An offscreen Qt check covers startup, the folder scan, grouping, search, offline controls, settings and local imports.

These checks do not exercise a live download, real model execution or every Linux desktop. They cover a subset of the development suite.

## Manual desktop review

1. Run `./run.sh` in a Linux graphical session. Check the title, version, and license information. Try the smallest window size and your normal screen scale.
2. Use Tab and Shift+Tab to navigate. Confirm focus is visible, including on the approval checkbox. Use Space to toggle a focused checkbox.
3. Open the offline example. Confirm that reviewing example sizes cannot start a download.
4. If you intentionally fetch public metadata, review a small eligible selection and use a new empty test directory. Confirm the unchecked approval box is easy to see. Changing the save-plan option should clear approval. Close the review without starting a transfer and confirm the folder remains empty.

## Report a problem

Include the application version, distribution, desktop session, Python and Qt versions, steps to reproduce, expected result and observed result. Use synthetic filenames and crop screenshots to the application. Remove personal paths, account names, tokens, signed URLs and model lists. Keep complete logs and verification records private. Do not post sensitive security details in a public issue.
