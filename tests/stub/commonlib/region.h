#pragma once
#include <stddef.h>
struct region{size_t offset,size;};
static inline size_t region_offset(const struct region*r){return r->offset;}
static inline size_t region_sz(const struct region*r){return r->size;}
