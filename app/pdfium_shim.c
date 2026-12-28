#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <pdfium/fpdfview.h>
#include <pdfium/fpdf_text.h>
#include <pdfium/fpdf_edit.h>

static int g_pdfium_init = 0;

static void ensure_init(void) {
    if (!g_pdfium_init) {
        FPDF_InitLibrary();
        g_pdfium_init = 1;
    }
}

int64_t indra_pdf_open(const uint8_t *path, int64_t path_len, const uint8_t *pass, int64_t pass_len) {
    ensure_init();
    if (!path || path_len <= 0) return 0;
    char *cpath = (char *)malloc((size_t)path_len + 1);
    if (!cpath) return 0;
    memcpy(cpath, path, (size_t)path_len);
    cpath[path_len] = '\0';
    char *cpass = NULL;
    if (pass && pass_len > 0) {
        cpass = (char *)malloc((size_t)pass_len + 1);
        if (cpass) {
            memcpy(cpass, pass, (size_t)pass_len);
            cpass[pass_len] = '\0';
        }
    }
    FPDF_DOCUMENT doc = FPDF_LoadDocument(cpath, cpass);
    free(cpath);
    if (cpass) free(cpass);
    return (int64_t)(uintptr_t)doc;
}

void indra_pdf_close(int64_t doc_handle) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (doc) FPDF_CloseDocument(doc);
}

int32_t indra_pdf_page_count(int64_t doc_handle) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc) return 0;
    return FPDF_GetPageCount(doc);
}

int32_t indra_pdf_page_dims(int64_t doc_handle, int32_t page_idx, double dpi, int32_t *out_wh) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc || !out_wh) return -1;
    FPDF_PAGE page = FPDF_LoadPage(doc, page_idx);
    if (!page) return -1;
    double w_pt = FPDF_GetPageWidth(page);
    double h_pt = FPDF_GetPageHeight(page);
    FPDF_ClosePage(page);
    double scale = dpi / 72.0;
    int32_t w = (int32_t)llround(w_pt * scale);
    int32_t h = (int32_t)llround(h_pt * scale);
    if (w < 1) w = 1;
    if (h < 1) h = 1;
    out_wh[0] = w;
    out_wh[1] = h;
    return 0;
}

static void count_text_obj_rec(FPDF_PAGEOBJECT obj, int depth, int32_t *total, int32_t *inv) {
    if (!obj || depth > 4) return;
    int t = FPDFPageObj_GetType(obj);
    if (t == FPDF_PAGEOBJ_TEXT) {
        (*total)++;
        if (FPDFTextObj_GetTextRenderMode(obj) == FPDF_TEXTRENDERMODE_INVISIBLE) {
            (*inv)++;
        }
    } else if (t == FPDF_PAGEOBJ_FORM) {
        int n = FPDFFormObj_CountObjects(obj);
        for (int i = 0; i < n; i++) {
            count_text_obj_rec(FPDFFormObj_GetObject(obj, i), depth + 1, total, inv);
        }
    }
}

static int is_rtl_cp(uint32_t cp) {
    return (cp >= 0x0590 && cp <= 0x08FF) ||
           (cp >= 0xFB1D && cp <= 0xFDFF) ||
           (cp >= 0xFE70 && cp <= 0xFEFF);
}

/* Returns 0 if text layer is sound, 1 if invisible text (render mode 3 > 5%), 2 if visual RTL (> 25%). */
int32_t indra_pdf_check_text_layer(int64_t doc_handle, int32_t page_idx) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc) return 1;
    FPDF_PAGE page = FPDF_LoadPage(doc, page_idx);
    if (!page) return 1;

    int32_t total_objs = 0, inv_objs = 0;
    int n_objs = FPDFPage_CountObjects(page);
    for (int i = 0; i < n_objs; i++) {
        count_text_obj_rec(FPDFPage_GetObject(page, i), 0, &total_objs, &inv_objs);
    }
    if (total_objs > 0 && (double)inv_objs / (double)total_objs > 0.05) {
        FPDF_ClosePage(page);
        return 1;
    }

    FPDF_TEXTPAGE tp = FPDFText_LoadPage(page);
    if (tp) {
        int nchars = FPDFText_CountChars(tp);
        int32_t rtl_pairs = 0, rtl_right = 0;
        int prev_rtl = 0;
        double prev_cx = 0.0;
        for (int i = 0; i < nchars; i++) {
            uint32_t cp = FPDFText_GetUnicode(tp, i);
            int rtl = is_rtl_cp(cp);
            if (rtl) {
                double l = 0, r = 0, b = 0, t = 0;
                FPDFText_GetCharBox(tp, i, &l, &r, &b, &t);
                double cx = 0.5 * (l + r);
                if (prev_rtl) {
                    rtl_pairs++;
                    if (cx > prev_cx) rtl_right++;
                }
                prev_cx = cx;
            }
            prev_rtl = rtl;
        }
        FPDFText_ClosePage(tp);
        if (rtl_pairs >= 20 && (double)rtl_right / (double)rtl_pairs > 0.25) {
            FPDF_ClosePage(page);
            return 2;
        }
    }

    FPDF_ClosePage(page);
    return 0;
}

int32_t indra_pdf_extract_text(int64_t doc_handle, int32_t page_idx, uint8_t *out_utf8, int32_t cap) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc || !out_utf8 || cap <= 0) return -1;
    FPDF_PAGE page = FPDF_LoadPage(doc, page_idx);
    if (!page) return -1;
    FPDF_TEXTPAGE tp = FPDFText_LoadPage(page);
    if (!tp) {
        FPDF_ClosePage(page);
        return -1;
    }
    int nchars = FPDFText_CountChars(tp);
    int32_t pos = 0;
    for (int i = 0; i < nchars; i++) {
        uint32_t cp = FPDFText_GetUnicode(tp, i);
        if (cp == 0) continue;
        if (cp == '\r') cp = '\n';
        if (cp < 0x80) {
            if (pos + 1 > cap) break;
            out_utf8[pos++] = (uint8_t)cp;
        } else if (cp < 0x800) {
            if (pos + 2 > cap) break;
            out_utf8[pos++] = (uint8_t)(0xC0 | (cp >> 6));
            out_utf8[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            if (pos + 3 > cap) break;
            out_utf8[pos++] = (uint8_t)(0xE0 | (cp >> 12));
            out_utf8[pos++] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
            out_utf8[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
        } else {
            if (pos + 4 > cap) break;
            out_utf8[pos++] = (uint8_t)(0xF0 | (cp >> 18));
            out_utf8[pos++] = (uint8_t)(0x80 | ((cp >> 12) & 0x3F));
            out_utf8[pos++] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
            out_utf8[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
        }
    }
    FPDFText_ClosePage(tp);
    FPDF_ClosePage(page);
    return pos;
}

int32_t indra_pdf_render_gray(int64_t doc_handle, int32_t page_idx, int32_t w, int32_t h, uint8_t *out_gray) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc || !out_gray || w <= 0 || h <= 0) return -1;
    FPDF_PAGE page = FPDF_LoadPage(doc, page_idx);
    if (!page) return -1;
    FPDF_BITMAP bmp = FPDFBitmap_Create(w, h, 0);
    if (!bmp) {
        FPDF_ClosePage(page);
        return -1;
    }
    FPDFBitmap_FillRect(bmp, 0, 0, w, h, 0xFFFFFFFF);
    FPDF_RenderPageBitmap(bmp, page, 0, 0, w, h, 0, FPDF_ANNOT);
    const uint8_t *buf = (const uint8_t *)FPDFBitmap_GetBuffer(bmp);
    int stride = FPDFBitmap_GetStride(bmp);
    for (int y = 0; y < h; y++) {
        const uint8_t *row = buf + (size_t)y * (size_t)stride;
        uint8_t *dst = out_gray + (size_t)y * (size_t)w;
        for (int x = 0; x < w; x++) {
            int32_t b = row[4 * x];
            int32_t g = row[4 * x + 1];
            int32_t r = row[4 * x + 2];
            dst[x] = (uint8_t)((19595 * r + 38470 * g + 7471 * b + 32768) >> 16);
        }
    }
    FPDFBitmap_Destroy(bmp);
    FPDF_ClosePage(page);
    return 0;
}

static int append_utf8(uint32_t cp, uint8_t *out, int32_t pos, int32_t cap) {
    if (cp == '\t') cp = ' ';
    if (cp < 0x80) {
        if (pos + 1 > cap) return pos;
        out[pos++] = (uint8_t)cp;
    } else if (cp < 0x800) {
        if (pos + 2 > cap) return pos;
        out[pos++] = (uint8_t)(0xC0 | (cp >> 6));
        out[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
    } else if (cp < 0x10000) {
        if (pos + 3 > cap) return pos;
        out[pos++] = (uint8_t)(0xE0 | (cp >> 12));
        out[pos++] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
        out[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
    } else {
        if (pos + 4 > cap) return pos;
        out[pos++] = (uint8_t)(0xF0 | (cp >> 18));
        out[pos++] = (uint8_t)(0x80 | ((cp >> 12) & 0x3F));
        out[pos++] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
        out[pos++] = (uint8_t)(0x80 | (cp & 0x3F));
    }
    return pos;
}

/* Extracts text-layer lines as "x0\ty0\tx1\ty1\ttext\n" in rendered pixel coordinates at `dpi`. */
int32_t indra_pdf_extract_spans(int64_t doc_handle, int32_t page_idx, double dpi, uint8_t *out_utf8, int32_t cap) {
    FPDF_DOCUMENT doc = (FPDF_DOCUMENT)(uintptr_t)doc_handle;
    if (!doc || !out_utf8 || cap <= 0) return -1;
    FPDF_PAGE page = FPDF_LoadPage(doc, page_idx);
    if (!page) return -1;

    double w_pt = FPDF_GetPageWidth(page);
    double h_pt = FPDF_GetPageHeight(page);
    double scale = dpi / 72.0;
    int w_px = (int)llround(w_pt * scale);
    int h_px = (int)llround(h_pt * scale);
    if (w_px < 1) w_px = 1;
    if (h_px < 1) h_px = 1;

    FPDF_TEXTPAGE tp = FPDFText_LoadPage(page);
    if (!tp) {
        FPDF_ClosePage(page);
        return 0;
    }

    int nchars = FPDFText_CountChars(tp);
    int32_t pos = 0;
    int has_line = 0;
    double lx0 = 0, ly0 = 0, lx1 = 0, ly1 = 0;
    double prev_cy = 0, prev_h = 0;
    uint8_t line_buf[4096];
    int32_t lpos = 0;

    for (int i = 0; i <= nchars; i++) {
        uint32_t cp = (i < nchars) ? FPDFText_GetUnicode(tp, i) : '\n';
        int is_break = (i == nchars || cp == '\r' || cp == '\n');
        double cx0 = 0, cy0 = 0, cx1 = 0, cy1 = 0;
        int has_box = 0;

        if (!is_break && cp != 0 && cp != ' ' && cp != '\t') {
            double l = 0, r = 0, b = 0, t = 0;
            if (FPDFText_GetCharBox(tp, i, &l, &r, &b, &t)) {
                int dx0 = 0, dy0 = 0, dx1 = 0, dy1 = 0;
                FPDF_PageToDevice(page, 0, 0, w_px, h_px, 0, l, t, &dx0, &dy0);
                FPDF_PageToDevice(page, 0, 0, w_px, h_px, 0, r, b, &dx1, &dy1);
                cx0 = (dx0 < dx1) ? dx0 : dx1;
                cx1 = (dx0 > dx1) ? dx0 : dx1;
                cy0 = (dy0 < dy1) ? dy0 : dy1;
                cy1 = (dy0 > dy1) ? dy0 : dy1;
                has_box = 1;
                double cy = 0.5 * (cy0 + cy1);
                double ch = (cy1 - cy0 > 1.0) ? (cy1 - cy0) : 1.0;
                if (has_line && fabs(cy - prev_cy) > 0.6 * ((prev_h > ch) ? prev_h : ch)) {
                    is_break = 1;
                }
            }
        }

        if (is_break && has_line && lpos > 0) {
            int32_t trim_end = lpos;
            while (trim_end > 0 && line_buf[trim_end - 1] == ' ') trim_end--;
            int32_t trim_start = 0;
            while (trim_start < trim_end && line_buf[trim_start] == ' ') trim_start++;
            if (trim_end > trim_start) {
                char hdr[128];
                int hlen = snprintf(hdr, sizeof(hdr), "%.1f\t%.1f\t%.1f\t%.1f\t", lx0, ly0, lx1, ly1);
                if (hlen > 0 && pos + hlen + (trim_end - trim_start) + 1 <= cap) {
                    memcpy(out_utf8 + pos, hdr, (size_t)hlen);
                    pos += hlen;
                    memcpy(out_utf8 + pos, line_buf + trim_start, (size_t)(trim_end - trim_start));
                    pos += (trim_end - trim_start);
                    out_utf8[pos++] = '\n';
                }
            }
            has_line = 0;
            lpos = 0;
        }

        if (i == nchars) break;
        if (cp == 0 || cp == '\r' || cp == '\n') continue;

        if (has_box) {
            if (!has_line) {
                lx0 = cx0; ly0 = cy0; lx1 = cx1; ly1 = cy1;
                prev_cy = 0.5 * (cy0 + cy1);
                prev_h = (cy1 - cy0 > 1.0) ? (cy1 - cy0) : 1.0;
                has_line = 1;
            } else {
                if (cx0 < lx0) lx0 = cx0;
                if (cy0 < ly0) ly0 = cy0;
                if (cx1 > lx1) lx1 = cx1;
                if (cy1 > ly1) ly1 = cy1;
                prev_cy = 0.5 * (cy0 + cy1);
                double ch = (cy1 - cy0 > 1.0) ? (cy1 - cy0) : 1.0;
                if (ch > prev_h) prev_h = ch;
            }
        }
        if (has_line || cp != ' ') {
            lpos = append_utf8(cp, line_buf, lpos, (int32_t)sizeof(line_buf));
        }
    }

    FPDFText_ClosePage(tp);
    FPDF_ClosePage(page);
    return pos;
}
