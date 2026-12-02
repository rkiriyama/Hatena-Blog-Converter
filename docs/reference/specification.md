# Blog to local html converter specification

> Transcribed from `Blog to local html converter specification.pdf` (supplied by the
> project owner). The PDF is the authoritative source; this copy exists so the
> requirements are versioned alongside the code. If you have the PDF, place it in
> this folder as well.

1. Implement as Windows standalone executable (.exe) with minimal GUI
2. Input is a blog entry URL
3. Output is a folder structure where generated html and downloaded images in a subfolder
4. Let the user specify output folder (should be persistent)
5. Must support Japanese character sets (UTF-8)

Sample blog URL:

https://skiri251.hatenablog.com/entry/2026/01/01/000000_1

Sample output and template Html: attached (`SAMPLE-OUTPUT-AND-TEMPLATE.html`).

## Basic sequences

1. Access input URL and acquire source html.
2. Parse input source html and find relevant texts.
3. If there are references to images on the server, download them to local subfolder specified.
4. Parse output html template and replace relevant texts with the ones found in the input source html.
5. Adjust the link to images in the input html to output html folder structure.

   Input:

   ```html
   <img src="https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127/20261127223156.jpg" width="1200" height="601" loading="lazy" title="" class="hatena-fotolife" itemprop="image">
   ```

   Output:

   ```html
   <img class="image" src="./specified-subfolder/20261127223156.jpg" border=1>
   ```
