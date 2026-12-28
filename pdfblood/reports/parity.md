# Parity against pdfplumber 0.11.11

| mode | pages with content, identical | empty on both sides | pages where we add content |
|---|---|---|---|
| chars | 257/257 (100.0%) | 7/7 | 0 |
| text | 257/257 (100.0%) | 7/7 | 0 |
| words | 257/257 (100.0%) | 7/7 | 0 |
| tables | 146/146 (100.0%) | 118/118 | 0 |
| tables_text | 228/228 (100.0%) | 36/36 | 0 |

`chars` is compared exactly (every bit of x0, x1, top, bottom, size); `words` within 0.01 pt; the rest exactly.

## Pages where we add content

- none

## Pages the oracle does not have (we return them, empty or not)

- issue-297-example.pdf page 1

## Pages with content for the oracle that we report an error on

- from-oss-fuzz/load/4591020179783680.pdf page 1: damaged_stream
- from-oss-fuzz/load/4652594248613888.pdf page 1: damaged_stream
- from-oss-fuzz/load/4715311080734720.pdf page 1: damaged_stream
- from-oss-fuzz/load/4833695495684096.pdf page 2: damaged_stream
- from-oss-fuzz/load/5452007745323008.pdf page 1: damaged_stream
- from-oss-fuzz/load/5903429863538688.pdf page 1: damaged_stream

## Pages the oracle returns empty without a word, for which we give the reason

- from-oss-fuzz/load/4591020179783680.pdf page 1: damaged_stream
- from-oss-fuzz/load/4652594248613888.pdf page 1: damaged_stream
- from-oss-fuzz/load/4715311080734720.pdf page 1: damaged_stream
- from-oss-fuzz/load/4833695495684096.pdf page 1: damaged_stream
- from-oss-fuzz/load/4833695495684096.pdf page 2: damaged_stream
- from-oss-fuzz/load/4927662560968704.pdf page 1: damaged_stream
- from-oss-fuzz/load/5452007745323008.pdf page 1: damaged_stream
- from-oss-fuzz/load/5903429863538688.pdf page 1: damaged_stream
- from-oss-fuzz/load/5914823472250880.pdf page 1: damaged_stream

## Differing files


## Crashes, hangs and bad output

- none

## Unreadable by the oracle (not counted)

- empty.pdf — oracle: PdfminerException; ours: exit 4: pdfblood: error[invalid_pdf]: not a PDF: the file is too short
- from-oss-fuzz/load/4646567755972608.pdf — oracle: MalformedPDFException; ours: exit 4: pdfblood: warning: the cross-reference data is damaged; the file was read by scanning it
pdfblood: error[invalid_pdf]: no readable pages
- from-oss-fuzz/load/4691742750474240.pdf — oracle: MalformedPDFException; ours: 1 pages
- from-oss-fuzz/load/4736668896133120.pdf — page 1 chars: oracle PdfminerException
- from-oss-fuzz/load/4736668896133120.pdf — page 1 text: oracle PdfminerException
- from-oss-fuzz/load/4736668896133120.pdf — page 1 words: oracle PdfminerException
- from-oss-fuzz/load/4736668896133120.pdf — page 1 tables: oracle PdfminerException
- from-oss-fuzz/load/4736668896133120.pdf — page 1 tables_text: oracle PdfminerException
- from-oss-fuzz/load/5177159198507008.pdf — oracle: PdfminerException; ours: 3 pages
- from-oss-fuzz/load/5809779695484928.pdf — oracle: PdfminerException; ours: 1 pages
- from-oss-fuzz/load/6013812888633344.pdf — oracle: PdfminerException; ours: exit 4: pdfblood: warning: the cross-reference data is damaged; the file was read by scanning it
pdfblood: error[invalid_pdf]: no readable pages
- from-oss-fuzz/load/6085913544818688.pdf — oracle: MalformedPDFException; ours: 1 pages
- from-oss-fuzz/load/6400141380878336.pdf — oracle: MalformedPDFException; ours: exit 4: pdfblood: warning: the cross-reference data is damaged; the file was read by scanning it
pdfblood: error[invalid_pdf]: no readable pages
- from-oss-fuzz/load/6515565732102144.pdf — page 1 chars: oracle PdfminerException
- from-oss-fuzz/load/6515565732102144.pdf — page 1 text: oracle PdfminerException
- from-oss-fuzz/load/6515565732102144.pdf — page 1 words: oracle PdfminerException
- from-oss-fuzz/load/6515565732102144.pdf — page 1 tables: oracle PdfminerException
- from-oss-fuzz/load/6515565732102144.pdf — page 1 tables_text: oracle PdfminerException
- password-example.pdf — oracle: PdfminerException; ours: exit 5: pdfblood: error[encrypted]: the document needs a password (set PDFBLOOD_PASSWORD)
