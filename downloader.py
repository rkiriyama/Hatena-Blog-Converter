"""Download article images and rewrite their references to local paths.

Responsibilities (implemented in Stage 4):
- Download each image into the per-entry image subfolder.
- Produce safe, unique filenames and report failed downloads.
- Rewrite ``<img>`` tags to ``<img class="image" src="./<subfolder>/<file>" border=1>``.
"""
