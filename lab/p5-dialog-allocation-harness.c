/* Isolated callback contract. logic-under-test.inc comes from the pinned source. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char *s; int len; } str;
typedef struct { str callid, fromtag, totag; } b2b_dlginfo_t;
typedef struct entity {
    b2b_dlginfo_t *dlginfo;
    struct entity *peer;
} b2bl_entity_id_t;
typedef struct { unsigned lifetime; } b2bl_tuple_t;

#define LITERAL(s) {s, sizeof(s) - 1}
#define LM_ERR(...) ((void)0)
#define LM_INFO(...) ((void)0)

static b2bl_tuple_t tuple = {55};
static b2bl_entity_id_t entity;
static unsigned max_duration = 90;
static const unsigned tick = 100;
static unsigned lock, allocations, releases, unlock_lifetime;
static uintptr_t unlock_dialog, dialog_during_free, last_freed;
static bool fail_allocation, entity_available = true;

static unsigned get_ticks(void) { return tick; }

static void B2BL_LOCK_GET(unsigned index)
{
    assert(index == 2 && lock == 0);
    lock = 1;
}

static void B2BL_LOCK_RELEASE(unsigned index)
{
    assert(index == 2 && lock == 1);
    unlock_lifetime = tuple.lifetime;
    unlock_dialog = (uintptr_t)entity.dlginfo;
    lock = 0;
}

static void *shm_malloc(size_t size)
{
    assert(lock == 1);
    ++allocations;
    if (fail_allocation) {
        fail_allocation = false;
        return NULL;
    }
    return malloc(size);
}

static void shm_free(void *allocation)
{
    assert(lock == 1 && allocation != NULL);
    ++releases;
    last_freed = (uintptr_t)allocation;
    dialog_during_free = (uintptr_t)entity.dlginfo;
    free(allocation);
}

static int b2bl_parse_key(str *key, unsigned *hash, unsigned *local)
{
    assert(memcmp(key->s, "tuple", sizeof("tuple") - 1) == 0);
    *hash = 2;
    *local = 7;
    return 0;
}

static b2bl_tuple_t *b2bl_search_tuple_safe(unsigned hash, unsigned local)
{
    assert(hash == 2 && local == 7 && lock == 1);
    return &tuple;
}

static b2bl_entity_id_t *b2bl_search_entity(b2bl_tuple_t *candidate, str *key,
                                          int src, b2bl_entity_id_t ***head)
{
    assert(candidate == &tuple && lock == 1 && src == 1);
    assert(memcmp(key->s, "entity", sizeof("entity") - 1) == 0 && *head == NULL);
    return entity_available ? &entity : NULL;
}

#include "logic-under-test.inc"

static void check_copy(const b2b_dlginfo_t *copy, const b2b_dlginfo_t *input)
{
    str actual[] = {copy->callid, copy->fromtag, copy->totag};
    str expected[] = {input->callid, input->fromtag, input->totag};
    for (size_t i = 0; i < sizeof(actual) / sizeof(*actual); ++i) {
        assert(actual[i].s != expected[i].s && actual[i].len == expected[i].len);
        assert(memcmp(actual[i].s, expected[i].s, actual[i].len) == 0);
    }
}

int main(void)
{
    str key = LITERAL("tuple"), id = LITERAL("entity");
    b2b_dlginfo_t old = {LITERAL("original call"), LITERAL("from"), LITERAL("earlier")};
    b2b_dlginfo_t next = {LITERAL("replacement"), LITERAL("new from"), LITERAL("confirmed")};

    B2BL_LOCK_GET(2);
    assert(entity_add_dlginfo(&entity, &old) == 0);
    B2BL_LOCK_RELEASE(2);
    uintptr_t original = (uintptr_t)entity.dlginfo;
    fail_allocation = true;
    assert(b2b_add_dlginfo(&key, &id, 1, &next, NULL) == -1);
    assert(lock == 0 && !fail_allocation && allocations == 2);
    bool dialog_preserved = releases == 0 && unlock_dialog == original;
    bool lifetime_preserved = unlock_lifetime == 55;
    printf("allocation failure: dialog_preserved=%d lifetime_preserved=%d\n",
           dialog_preserved, lifetime_preserved);
    if (!dialog_preserved || !lifetime_preserved) {
        free(entity.dlginfo);
        return 1;
    }
    check_copy(entity.dlginfo, &old);

    entity_available = false;
    assert(b2b_add_dlginfo(&key, &id, 1, &next, NULL) == -1);
    assert(lock == 0 && allocations == 2 && releases == 0);
    assert(unlock_lifetime == 55 && unlock_dialog == original);
    entity_available = true;

    assert(b2b_add_dlginfo(&key, &id, 1, &next, NULL) == 0);
    assert(lock == 0 && allocations == 3 && releases == 1);
    assert(last_freed == original && unlock_dialog != original);
    assert(unlock_dialog == dialog_during_free && unlock_lifetime == tick + max_duration);
    check_copy(entity.dlginfo, &next);

    max_duration = 0;
    assert(b2b_add_dlginfo(&key, &id, 1, &next, NULL) == 0);
    assert(lock == 0 && allocations == 4 && releases == 2 && unlock_lifetime == 0);
    check_copy(entity.dlginfo, &next);
    free(entity.dlginfo);

    entity.dlginfo = NULL;
    tuple.lifetime = 55;
    fail_allocation = true;
    assert(b2b_add_dlginfo(&key, &id, 1, &next, NULL) == -1);
    assert(lock == 0 && !fail_allocation && allocations == 5 && releases == 2);
    assert(unlock_dialog == 0 && unlock_lifetime == 55);
    puts("missing entity, successful retry, unlimited connected lifetime and first allocation failure: PASS");
    return 0;
}
