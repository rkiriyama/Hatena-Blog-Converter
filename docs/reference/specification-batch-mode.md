# Blog to local html converter specification — Batch Mode

Transcribed from `Blog to local html converter specification (Batch Mode).pdf`
(3 pages). The layout sample it refers to is kept unchanged as
[Sample-list.html](Sample-list.html) (Shift_JIS, as supplied).
Text highlighted in the PDF is marked **bold** here.

## Batch Mode

1. Inputs:
   1. A path to a text file which contains multiple URLs in separate lines (instead of a
      single URL)
   2. Texts to be output in `<h2></h2>` and `<h3></h3>` section near the top of the
      template. E.g.

      ```html
      <!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN" "http://www.w3.org/TR/html4/loose.dtd">
      <html lang="ja">
      <head>
      <meta http-equiv="Content-Type" content="text/html; charset=UTF-8">
      <meta http-equiv="Content-Style-Type" content="text/css">
      <title>THIS IS THE TITLE</title>
              <link href="../res/styles.css" rel=stylesheet>
      </head>

      <body>

      <table align="center" cellpadding="0" cellspacing="0" border="0" width="1024" height="40">
              <tr>
                      <td align="left" nowrap width="33%">
                              <h2></h2>        ← highlighted
                              <h3></h3>        ← highlighted
                      </td>
              </tr>
      </table>
      ```

2. Read an URL from the text file and perform what "Convert" button does. BUT do not
   display "Save As" dialog and just use the file name you generate.

3. Once all the URLs are converted to local htmls, adjust the Prev/Next links exist at
   the top and bottom of the htmls. e.g.

   ```html
   <table border="0" align="center" cellspacing="0" cellpadding="2" width="100%">
    <tr align="center">
           <td nowrap>
                   <h3>
                   <a href="#">Prev 前へ</a>          ← highlighted
                   </h3>
           </td>
           <td nowrap>
                   <h3>
                   <a href="list.html">一覧へ</a>
                   </h3>
           </td>
           <td nowrap>
                   <h3>
                   <a href="#">Next 次へ</a>          ← highlighted
                   </h3>
           </td>
    </tr>
   </table>
   ```

   Should become something like (shown in bold in the PDF):

   ```html
   <table border="0" align="center" cellspacing="0" cellpadding="2" width="100%">
    <tr align="center">
           <td nowrap>
                   <h3>
                   <a href="index10-30.html">Prev 前へ</a>          ← highlighted
                   </h3>
           </td>
           <td nowrap>
                   <h3>
                   <a href="list.html">一覧へ</a>
                   </h3>
           </td>
           <td nowrap>
                   <h3>
                   <a href="index11-01.html">Next 次へ</a>          ← highlighted
                   </h3>
           </td>
    </tr>
   </table>
   ```

   For the first and last htmls generated, there is no Prev or Next link.
   So they should be:

   ```html
   <a ><font color="grey">Prev 前へ</font></a>
   <a ><font color="grey">Next 次へ</font></a>
   ```

4. Also generate "list.html" which contains links to all the local htmls with a title,
   `<h2></h2>`, `<h3></h3>` texts. Sample is attached
   ([Sample-list.html](Sample-list.html)).
