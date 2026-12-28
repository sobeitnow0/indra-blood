#include <stdint.h>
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
