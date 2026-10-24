/* Boundary fixture for extracted real xfdesktop 4.20.2 render-start/completion
 * functions. External GLib/GTK/renderer effects are deterministic stubs here;
 * this is not a full GTK signal-loop or live graphical acceptance test. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int gboolean;
typedef char gchar;
typedef int gint;
typedef unsigned long gulong;
typedef void *gpointer;
typedef struct { int x, y, width, height; } GdkRectangle;
typedef struct { double red, green, blue, alpha; } GdkRGBA;
typedef struct { GdkRectangle geometry; } XfwMonitor;
typedef struct GList { void *data; struct GList *next; } GList;
typedef struct { GList *monitors; } XfwScreen;
typedef struct { int unused; } XfconfChannel;
typedef struct { int unused; } GFile;
typedef struct { int unused; } GError;
typedef struct { bool cancelled; } GCancellable;
typedef struct { int width, height; } cairo_surface_t;
typedef int XfceBackdropColorStyle;
typedef int XfceBackdropImageStyle;
enum { XFCE_BACKDROP_COLOR_TRANSPARENT, XFCE_BACKDROP_IMAGE_ZOOMED };
typedef struct { XfwMonitor *xfwmonitor; GdkRectangle device_geometry; } Monitor;
typedef void (*GetImageSurfaceCallback)(cairo_surface_t *, GdkRectangle *, GFile *, GError *, void *);
typedef struct { XfconfChannel *channel; XfwScreen *xfw_screen; GdkRectangle screen_geometry; void *in_progress_rendering; } XfdesktopBackdropManager;
typedef struct { GCancellable *cancellable; gulong cancellation_forward_id; Monitor *monitor; GetImageSurfaceCallback callback; void *callback_user_data; } RenderInstanceData;
typedef struct { XfdesktopBackdropManager *manager; GCancellable *main_cancellable; char *property_prefix; gboolean is_spanning; GFile *image_file; GList *instances; } RenderData;
typedef struct { GCancellable *cancellable; int width, height; void (*complete)(cairo_surface_t *, int, int, GError *, void *); void *data; } PendingRender;
static PendingRender pending[8];
static int pending_count, completed_count;
static GdkRectangle completed_region;
static cairo_surface_t completed_surface;

#define TRUE 1
#define FALSE 0
#define G_OBJECT(p) (p)
#define XFW_MONITOR(p) ((XfwMonitor *)(p))
#define G_CALLBACK(p) (p)
#define g_new0(type, count) ((type *)calloc((count), sizeof(type)))
#define g_return_if_fail(test) assert(test)
#define g_return_val_if_fail(test, fallback) assert(test)
#define DBG(...) ((void)0)
#define g_object_add_weak_pointer(object, pointer) ((void)(object), (void)(pointer))
#define g_object_ref(p) (p)
#define g_free free
static GList *xfw_screen_get_monitors(XfwScreen *screen) { return screen->monitors; }
static void xfw_monitor_get_physical_geometry(XfwMonitor *monitor, GdkRectangle *out) { *out = monitor->geometry; }
static void gdk_rectangle_union(const GdkRectangle *a, const GdkRectangle *b, GdkRectangle *out) {
    int x = a->x < b->x ? a->x : b->x, y = a->y < b->y ? a->y : b->y;
    int right = a->x + a->width > b->x + b->width ? a->x + a->width : b->x + b->width;
    int bottom = a->y + a->height > b->y + b->height ? a->y + a->height : b->y + b->height;
    *out = (GdkRectangle){x, y, right - x, bottom - y};
}
static char *g_strdup(const char *text) { size_t n = strlen(text) + 1; char *copy = malloc(n); memcpy(copy, text, n); return copy; }
static char *g_strconcat(const char *a, const char *b, void *sentinel) {
    assert(sentinel == NULL); char *out = malloc(strlen(a) + strlen(b) + 1); strcpy(out, a); strcat(out, b); return out;
}
static int xfconf_channel_get_int(XfconfChannel *channel, const char *name, int fallback) { (void)channel; (void)name; return fallback; }
static char *xfconf_channel_get_string(XfconfChannel *channel, const char *name, void *fallback) { (void)channel; (void)name; (void)fallback; return NULL; }
static GdkRGBA fetch_color(XfconfChannel *channel, const char *name) { (void)channel; (void)name; return (GdkRGBA){0}; }
static GFile *g_file_new_for_path(const char *path) { (void)path; return NULL; }
static GCancellable *g_cancellable_new(void) { return calloc(1, sizeof(GCancellable)); }
static void forward_cancellation(GCancellable *a, GCancellable *b) { (void)a; b->cancelled = true; }
static gulong g_cancellable_connect(GCancellable *c, void (*callback)(GCancellable *, GCancellable *), GCancellable *data, void *destroy) {
    (void)c; (void)callback; (void)data; (void)destroy; return 1;
}
static Monitor *monitor_ref(Monitor *monitor) { return monitor; }
static GList *g_list_append(GList *list, void *data) {
    GList *node = calloc(1, sizeof(GList)); node->data = data;
    if (!list) return node;
    GList *tail = list; while (tail->next) tail = tail->next; tail->next = node; return list;
}
static void g_hash_table_insert(void *table, char *key, RenderData *value) { (void)table; (void)value; free(key); }
static void render_finished(cairo_surface_t *, int, int, GError *, void *);
static void xfdesktop_backdrop_render(GCancellable *cancellable, int color_style, GdkRGBA *c1, GdkRGBA *c2,
    int image_style, GFile *image, int width, int height,
    void (*complete)(cairo_surface_t *, int, int, GError *, void *), void *data) {
    (void)color_style; (void)c1; (void)c2; (void)image_style; (void)image;
    assert(pending_count < 8);
    pending[pending_count++] = (PendingRender){cancellable, width, height, complete, data};
}

/* EXTRACTED_FUNCTIONS */

static void render_finished(cairo_surface_t *surface, int width, int height, GError *error, void *data) {
    (void)width; (void)height; (void)error;
    RenderData *render = data;
    for (GList *l = render->instances; l; l = l->next) {
        RenderInstanceData *instance = l->data;
        notify_complete(surface, instance->monitor, render->is_spanning, NULL,
                        instance->callback, instance->callback_user_data);
    }
}
static void observe(cairo_surface_t *surface, GdkRectangle *region, GFile *image, GError *error, void *data) {
    (void)image; (void)error; (void)data;
    completed_count++; completed_surface = *surface; completed_region = *region;
}
static void finish(int index) {
    PendingRender *render = &pending[index];
    if (!render->cancellable->cancelled) {
        cairo_surface_t surface = {render->width, render->height};
        render->complete(&surface, render->width, render->height, NULL, render->data);
    }
}
static void check(int condition) { if (!condition) exit(87); }
int main(int argc, char **argv) {
    assert(argc == 2);
    const char *scenario = argv[1];
    XfwMonitor native = { .geometry = {0, 0, 1125, 2115} };
    Monitor monitor = { &native, {0, 0, 1280, 720} };
    GList first = {&native, NULL};
    XfwScreen screen = {&first};
    XfconfChannel channel = {0};
    XfdesktopBackdropManager manager = {&channel, &screen, {0, 0, 1280, 720}, NULL};
    GCancellable cancel = {0};
    const GdkRectangle old_cache = monitor.device_geometry;
    if (!strcmp(scenario, "completion-before-notify")) {
        cairo_surface_t surface = {1125, 2115};
        notify_complete(&surface, &monitor, FALSE, NULL, observe, NULL);
        check(completed_region.width == 1125 && completed_region.height == 2115);
    } else if (!strcmp(scenario, "spanning-current-union")) {
        XfwMonitor other = { .geometry = {1125, 0, 800, 600} };
        GList second = {&other, NULL}; first.next = &second;
        create_backdrop(&manager, &cancel, g_strdup("/span"), &monitor, TRUE, observe, NULL);
        check(pending[0].width == 1925 && pending[0].height == 2115);
        check(manager.screen_geometry.width == 1280 && manager.screen_geometry.height == 720);
        finish(0);
        check(completed_surface.width == 1925 && completed_region.width == 1125);
    } else {
        if (!strcmp(scenario, "manager-first")) monitor.device_geometry = native.geometry;
        if (!strcmp(scenario, "unchanged")) native.geometry = monitor.device_geometry;
        create_backdrop(&manager, &cancel, g_strdup("/screen0/monitorVNC-0/workspace0"), &monitor, FALSE, observe, NULL);
        check(pending[0].width == native.geometry.width && pending[0].height == native.geometry.height);
        if (!strcmp(scenario, "two-quick-resizes")) {
            pending[0].cancellable->cancelled = true;
            native.geometry = (GdkRectangle){0, 0, 1170, 2200};
            create_backdrop(&manager, &cancel, g_strdup("/screen0/monitorVNC-0/workspace0"), &monitor, FALSE, observe, NULL);
            check(pending[1].width == 1170 && pending[1].height == 2200);
            check(!memcmp(&monitor.device_geometry, &old_cache, sizeof(old_cache)));
            monitor.device_geometry = native.geometry;
            finish(0); finish(1);
        } else {
            if (!strcmp(scenario, "initial-render-before-notify"))
                check(!memcmp(&monitor.device_geometry, &old_cache, sizeof(old_cache)));
            monitor.device_geometry = native.geometry;
            finish(0);
        }
        check(completed_count == 1);
        check(completed_surface.width == native.geometry.width && completed_surface.height == native.geometry.height);
        check(completed_region.width == native.geometry.width && completed_region.height == native.geometry.height);
    }
    puts("PASS");
    return 0;
}
