#define CST_OBJ_MAX_BYTES (512U * 1024U)
#define CST_OBJ_MAX_VERTICES I915_TKERNEL_3D_TEXTURE_MESH_MAX_VERTICES
#define CST_OBJ_MAX_INDICES I915_TKERNEL_3D_TEXTURE_MESH_MAX_INDICES
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
#define CST_OBJ_MAX_MATERIALS 64U
#define CST_OBJ_MATERIAL_NAME_BYTES 64U
#define CST_OBJ_MTL_MAX_BYTES (64U * 1024U)
struct cst_obj_material {
    char name[CST_OBJ_MATERIAL_NAME_BYTES];
    uint32_t color;
    uint32_t has_color;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    uint32_t has_texture;
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    char texture_name[CST_OBJ_MATERIAL_NAME_BYTES];
    uint32_t atlas_x, atlas_y, texture_width, texture_height;
    uint32_t exact_white;
#endif
};
#endif

struct cst_obj_position {
    int32_t x, y, z;
};

struct cst_obj_model {
    struct cst_obj_position positions[CST_OBJ_MAX_VERTICES];
    uint16_t source_indices[CST_OBJ_MAX_INDICES];
#if I915_GPU_OBJ_UV_TEXTURE_TEST
    int32_t texcoords[CST_OBJ_MAX_VERTICES][2];
    uint16_t source_texcoords[CST_OBJ_MAX_INDICES];
#endif
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    struct cst_obj_material materials[CST_OBJ_MAX_MATERIALS];
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    uint8_t source_materials[CST_OBJ_MAX_INDICES];
#endif
    uint32_t material_count;
#endif
    uint8_t quad_start[CST_OBJ_MAX_INDICES];
    struct i915_tkernel_3d_texture_mesh_vertex vertices[CST_OBJ_MAX_INDICES];
    uint16_t indices[CST_OBJ_MAX_INDICES];
    uint32_t position_count, source_index_count, index_count;
    uint32_t ignored_attributes, skipped_triangles;
};

struct cst_obj_token {
    const unsigned char *data;
    size_t size;
};

static int cst_obj_space(unsigned char c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\v' || c == '\f';
}

static int cst_obj_token_next(const unsigned char **cursor, const unsigned char *end,
    struct cst_obj_token *token)
{
    const unsigned char *p = *cursor;
    while (p < end && cst_obj_space(*p))
        p++;
    if (p == end || *p == '#') {
        *cursor = end;
        return 0;
    }
    token->data = p;
    while (p < end && !cst_obj_space(*p) && *p != '#')
        p++;
    token->size = (size_t)(p - token->data);
    *cursor = p;
    return 1;
}

static int cst_obj_token_is(const struct cst_obj_token *token, const char *text)
{
    size_t length = strlen(text);
    return token->size == length && memcmp(token->data, text, length) == 0;
}

/* Coordinates are fixed-point millionths, bounded before projection. */
static int cst_obj_decimal(const struct cst_obj_token *token, int32_t *value)
{
    size_t i = 0U;
    uint32_t whole = 0U, fraction = 0U, digits = 0U, seen = 0U;
    int negative = 0;
    if (i < token->size && (token->data[i] == '-' || token->data[i] == '+'))
        negative = token->data[i++] == '-';
    while (i < token->size && token->data[i] >= '0' && token->data[i] <= '9') {
        uint32_t digit = (uint32_t)(token->data[i++] - '0');
        if (whole > (1000U - digit) / 10U)
            return -1;
        whole = whole * 10U + digit;
        seen = 1U;
    }
    if (i < token->size && token->data[i] == '.') {
        i++;
        while (i < token->size && token->data[i] >= '0' && token->data[i] <= '9') {
            uint32_t digit = (uint32_t)(token->data[i++] - '0');
            if (digits < 6U) {
                fraction = fraction * 10U + digit;
                digits++;
            } else if (digit != 0U) {
                return -1;
            }
            seen = 1U;
        }
    }
    if (!seen || i != token->size)
        return -1;
    while (digits++ < 6U)
        fraction *= 10U;
    if (whole == 1000U && fraction != 0U)
        return -1;
    *value = (int32_t)(whole * 1000000U + fraction);
    if (negative)
        *value = -*value;
    return 0;
}

#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
static int cst_obj_material_name_valid(const struct cst_obj_token *token)
{
    size_t i;
    if (token->size == 0U || token->size >= CST_OBJ_MATERIAL_NAME_BYTES)
        return 0;
    for (i = 0U; i < token->size; i++) {
        unsigned char c = token->data[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.'))
            return 0;
    }
    return 1;
}

static int cst_obj_material_find(const struct cst_obj_model *model,
    const struct cst_obj_token *name)
{
    uint32_t i;
    for (i = 0U; i < model->material_count; i++)
        if (cst_obj_token_is(name, model->materials[i].name))
            return (int)i;
    return -1;
}

#if I915_GPU_OBJ_MTL_ATLAS_TEST
static int cst_obj_texture_name_valid(const struct cst_obj_token *token)
{
    static const char prefix[] = "etkernel-texture-";
    static const char suffix[] = ".ppm";
    size_t i;
    if (token->size <= sizeof(prefix) - 1U + sizeof(suffix) - 1U ||
        token->size >= CST_OBJ_MATERIAL_NAME_BYTES ||
        memcmp(token->data, prefix, sizeof(prefix) - 1U) != 0 ||
        memcmp(token->data + token->size - (sizeof(suffix) - 1U),
               suffix, sizeof(suffix) - 1U) != 0)
        return 0;
    for (i = sizeof(prefix) - 1U; i < token->size - (sizeof(suffix) - 1U); i++) {
        unsigned char c = token->data[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

static int cst_obj_material_complete(const struct cst_obj_material *material)
{
    return material->has_color &&
        (!material->has_texture || material->exact_white);
}
#endif

static int cst_obj_mtl_parse(const unsigned char *data, size_t size,
    struct cst_obj_model *model, uint32_t *error_line)
{
    size_t offset = 0U;
    uint32_t line = 0U;
    struct cst_obj_material *current = NULL;
    if (data == NULL || model == NULL || error_line == NULL || size > CST_OBJ_MTL_MAX_BYTES)
        return -1;
    model->material_count = 0U;
    while (offset < size) {
        const unsigned char *p = data + offset, *end = p;
        struct cst_obj_token kind, token;
        line++;
        while ((size_t)(end - data) < size && *end != '\n') {
            if (*end == 0U)
                goto invalid_mtl;
            end++;
        }
        offset = (size_t)(end - data) + ((size_t)(end - data) < size ? 1U : 0U);
        if (!cst_obj_token_next(&p, end, &kind))
            continue;
        if (cst_obj_token_is(&kind, "newmtl")) {
            if ((current != NULL && (!current->has_color
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
                || !current->has_texture
#elif I915_GPU_OBJ_MTL_ATLAS_TEST
                || !cst_obj_material_complete(current)
#endif
                )) ||
                model->material_count == CST_OBJ_MAX_MATERIALS ||
                !cst_obj_token_next(&p, end, &token) ||
                !cst_obj_material_name_valid(&token) ||
                cst_obj_material_find(model, &token) >= 0)
                goto invalid_mtl;
            current = &model->materials[model->material_count++];
            memcpy(current->name, token.data, token.size);
            current->name[token.size] = '\0';
            current->has_color = 0U;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
            current->has_texture = 0U;
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST
            current->exact_white = 1U;
#endif
            if (cst_obj_token_next(&p, end, &token))
                goto invalid_mtl;
        } else if (cst_obj_token_is(&kind, "Kd")) {
            uint32_t i, color = 0xff000000U;
            if (current == NULL || current->has_color)
                goto invalid_mtl;
            for (i = 0U; i < 3U; i++) {
                int32_t value;
                uint32_t channel;
                if (!cst_obj_token_next(&p, end, &token) ||
                    cst_obj_decimal(&token, &value) || value < 0 || value > 1000000)
                    goto invalid_mtl;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
                if (value != 1000000)
                    goto invalid_mtl;
#elif I915_GPU_OBJ_MTL_ATLAS_TEST
                if (value != 1000000)
                    current->exact_white = 0U;
#endif
                channel = (uint32_t)(((int64_t)value * 255 + 500000) / 1000000);
                color |= channel << (16U - 8U * i);
            }
            if (cst_obj_token_next(&p, end, &token))
                goto invalid_mtl;
            current->color = color;
            current->has_color = 1U;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
        } else if (cst_obj_token_is(&kind, "map_Kd")) {
            if (current == NULL || current->has_texture ||
                !cst_obj_token_next(&p, end, &token))
                goto invalid_mtl;
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
            if (!cst_obj_token_is(&token, "etkernel-texture-input.ppm"))
#else
            if (!cst_obj_texture_name_valid(&token))
#endif
                goto invalid_mtl;
#if I915_GPU_OBJ_MTL_ATLAS_TEST
            memcpy(current->texture_name, token.data, token.size);
            current->texture_name[token.size] = '\0';
#endif
            if (cst_obj_token_next(&p, end, &token))
                goto invalid_mtl;
            current->has_texture = 1U;
#endif
        } else {
            goto invalid_mtl;
        }
    }
    if (current == NULL || !current->has_color
#if I915_GPU_OBJ_MTL_TEXTURE_TEST
        || !current->has_texture
#elif I915_GPU_OBJ_MTL_ATLAS_TEST
        || !cst_obj_material_complete(current)
#endif
        )
        goto invalid_mtl;
    *error_line = 0U;
    return 0;
invalid_mtl:
    *error_line = line;
    model->material_count = 0U;
    return -1;
}
#endif

static int cst_obj_index_part(const unsigned char *data, size_t size,
    uint32_t count, uint32_t *index)
{
    size_t i = 0U;
    uint32_t number = 0U;
    int negative = 0;
    if (i < size && (data[i] == '-' || data[i] == '+'))
        negative = data[i++] == '-';
    if (i == size)
        return -1;
    for (; i < size; i++) {
        uint32_t digit;
        if (data[i] < '0' || data[i] > '9')
            return -1;
        digit = (uint32_t)(data[i] - '0');
        if (number > (0xffffffffU - digit) / 10U)
            return -1;
        number = number * 10U + digit;
    }
    if (number == 0U || number > count)
        return -1;
    *index = negative ? count - number : number - 1U;
    return 0;
}

static int cst_obj_face_index(const struct cst_obj_token *token,
    uint32_t vertices, uint32_t texcoords, uint32_t normals, uint16_t *index
#if I915_GPU_OBJ_UV_TEXTURE_TEST
    , uint16_t *texcoord
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    , int require_uv
#endif
    )
{
    size_t i, first = token->size, second = token->size;
    uint32_t parsed, ignored;
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    *texcoord = 0xffffU;
#endif
    for (i = 0U; i < token->size; i++) {
        if (token->data[i] == '/') {
            if (first == token->size)
                first = i;
            else if (second == token->size)
                second = i;
            else
                return -1;
        }
    }
    if (cst_obj_index_part(token->data, first, vertices, &parsed) != 0)
        return -1;
    if (first != token->size) {
        size_t end = second == token->size ? token->size : second;
        if (end > first + 1U) {
            if (cst_obj_index_part(token->data + first + 1U, end - first - 1U,
                    texcoords, &ignored) != 0)
                return -1;
#if I915_GPU_OBJ_UV_TEXTURE_TEST
            *texcoord = (uint16_t)ignored;
#endif
        } else if (second == token->size) {
            return -1;
        }
        if (second != token->size &&
            cst_obj_index_part(token->data + second + 1U, token->size - second - 1U,
                normals, &ignored) != 0)
            return -1;
    }
#if I915_GPU_OBJ_UV_TEXTURE_TEST
#if I915_GPU_OBJ_MTL_ATLAS_TEST
    if (require_uv && (first == token->size || first + 1U == second))
#else
    if (first == token->size || first + 1U == second)
#endif
        return -1;
#endif
    *index = (uint16_t)parsed;
    return 0;
}

static int cst_obj_parse(const unsigned char *data, size_t size,
    struct cst_obj_model *model, uint32_t *error_line)
{
    size_t offset = 0U;
    uint32_t line = 0U, texcoords = 0U, normals = 0U;
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    int current_material = -1;
    uint32_t material_library = 0U;
#endif
    if (data == NULL || model == NULL || error_line == NULL || size > CST_OBJ_MAX_BYTES)
        return -1;
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
    if (model->material_count == 0U || model->material_count > CST_OBJ_MAX_MATERIALS)
        return -1;
#endif
    model->position_count = model->source_index_count = model->index_count = 0U;
    model->ignored_attributes = model->skipped_triangles = 0U;
    memset(model->quad_start, 0, sizeof(model->quad_start));
    while (offset < size) {
        const unsigned char *p = data + offset, *end = p;
        struct cst_obj_token kind, token;
        line++;
        while ((size_t)(end - data) < size && *end != '\n') {
            if (*end == 0U)
                goto invalid;
            end++;
        }
        offset = (size_t)(end - data) + ((size_t)(end - data) < size ? 1U : 0U);
        if (!cst_obj_token_next(&p, end, &kind))
            continue;
        if (cst_obj_token_is(&kind, "v")) {
            struct cst_obj_position *v;
            if (model->position_count >= CST_OBJ_MAX_VERTICES)
                goto invalid;
            v = &model->positions[model->position_count];
            if (!cst_obj_token_next(&p, end, &token) || cst_obj_decimal(&token, &v->x) ||
                !cst_obj_token_next(&p, end, &token) || cst_obj_decimal(&token, &v->y) ||
                !cst_obj_token_next(&p, end, &token) || cst_obj_decimal(&token, &v->z) ||
                cst_obj_token_next(&p, end, &token))
                goto invalid;
            model->position_count++;
        } else if (cst_obj_token_is(&kind, "f")) {
            uint16_t face[4];
#if I915_GPU_OBJ_UV_TEXTURE_TEST
            uint16_t face_uv[4];
#endif
            uint32_t n = 0U;
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
            if (current_material < 0 || !material_library)
                goto invalid;
#endif
            while (cst_obj_token_next(&p, end, &token)) {
                if (n == 4U || cst_obj_face_index(&token, model->position_count,
                        texcoords, normals, &face[n]
#if I915_GPU_OBJ_UV_TEXTURE_TEST
                        , &face_uv[n]
#endif
#if I915_GPU_OBJ_MTL_ATLAS_TEST
                        , model->materials[current_material].has_texture != 0U
#endif
                        ) != 0)
                    goto invalid;
                n++;
            }
            if (n < 3U || model->source_index_count > CST_OBJ_MAX_INDICES - (n == 4U ? 6U : 3U))
                goto invalid;
            if (n == 4U)
                model->quad_start[model->source_index_count] = 1U;
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
            memset(&model->source_materials[model->source_index_count], current_material,
                n == 4U ? 6U : 3U);
#endif
#if I915_GPU_OBJ_UV_TEXTURE_TEST
            model->source_texcoords[model->source_index_count] = face_uv[0];
            model->source_texcoords[model->source_index_count + 1U] = face_uv[1];
            model->source_texcoords[model->source_index_count + 2U] = face_uv[2];
            if (n == 4U) {
                model->source_texcoords[model->source_index_count + 3U] = face_uv[0];
                model->source_texcoords[model->source_index_count + 4U] = face_uv[2];
                model->source_texcoords[model->source_index_count + 5U] = face_uv[3];
            }
#endif
            model->source_indices[model->source_index_count++] = face[0];
            model->source_indices[model->source_index_count++] = face[1];
            model->source_indices[model->source_index_count++] = face[2];
            if (n == 4U) {
                model->source_indices[model->source_index_count++] = face[0];
                model->source_indices[model->source_index_count++] = face[2];
                model->source_indices[model->source_index_count++] = face[3];
            }
        } else if (cst_obj_token_is(&kind, "vt") || cst_obj_token_is(&kind, "vn")) {
#if I915_GPU_OBJ_UV_TEXTURE_TEST
            if (cst_obj_token_is(&kind, "vt")) {
                int32_t u, v;
                if (texcoords >= CST_OBJ_MAX_VERTICES ||
                    !cst_obj_token_next(&p, end, &token) || cst_obj_decimal(&token, &u) ||
                    !cst_obj_token_next(&p, end, &token) || cst_obj_decimal(&token, &v) ||
                    cst_obj_token_next(&p, end, &token) ||
                    u < 0 || u > 1000000 || v < 0 || v > 1000000)
                    goto invalid;
                model->texcoords[texcoords][0] = (int32_t)((int64_t)u * 65536 / 1000000);
                model->texcoords[texcoords][1] = 65536 -
                    (int32_t)((int64_t)v * 65536 / 1000000);
                texcoords++;
                continue;
            }
#endif
            if (!cst_obj_token_next(&p, end, &token))
                goto invalid;
            if (cst_obj_token_is(&kind, "vt"))
                texcoords++;
            else
                normals++;
            model->ignored_attributes = 1U;
        }
#if I915_GPU_OBJ_MTL_COLOR_TEST || I915_GPU_OBJ_MTL_TEXTURE_TEST || I915_GPU_OBJ_MTL_ATLAS_TEST
        else if (cst_obj_token_is(&kind, "mtllib")) {
            if (material_library || !cst_obj_token_next(&p, end, &token) ||
                !cst_obj_token_is(&token, "etkernel-model.mtl") ||
                cst_obj_token_next(&p, end, &token))
                goto invalid;
            material_library = 1U;
        } else if (cst_obj_token_is(&kind, "usemtl")) {
            if (!material_library || !cst_obj_token_next(&p, end, &token) ||
                (current_material = cst_obj_material_find(model, &token)) < 0 ||
                cst_obj_token_next(&p, end, &token))
                goto invalid;
        }
#endif
        else if (cst_obj_token_is(&kind, "o") || cst_obj_token_is(&kind, "g") ||
                   cst_obj_token_is(&kind, "s") || cst_obj_token_is(&kind, "mtllib") ||
                   cst_obj_token_is(&kind, "usemtl")) {
            if (cst_obj_token_is(&kind, "mtllib") || cst_obj_token_is(&kind, "usemtl"))
                model->ignored_attributes = 1U;
        } else {
            goto invalid;
        }
    }
    if (model->position_count < 3U || model->source_index_count < 3U)
        goto invalid;
    *error_line = 0U;
    return 0;
invalid:
    *error_line = line;
    return -1;
}

static int64_t cst_obj_edge(int32_t ax, int32_t ay, int32_t bx, int32_t by,
    int32_t px, int32_t py)
{
    return (int64_t)(bx - ax) * (py - ay) - (int64_t)(by - ay) * (px - ax);
}

static int cst_obj_triangle_visible(const struct i915_tkernel_3d_texture_mesh_vertex *v)
{
    int32_t x[3], y[3], minx = 1024, miny = 1024, maxx = 0, maxy = 0;
    int32_t px, py, i;
    int64_t area, sign;
    for (i = 0; i < 3; i++) {
        x[i] = (int32_t)(v[i].x_q16_16 / 4096U);
        y[i] = (int32_t)(v[i].y_q16_16 / 4096U);
        if (x[i] < minx) minx = x[i];
        if (y[i] < miny) miny = y[i];
        if (x[i] > maxx) maxx = x[i];
        if (y[i] > maxy) maxy = y[i];
    }
    area = cst_obj_edge(x[0], y[0], x[1], y[1], x[2], y[2]);
    if (!area)
        return 0;
    sign = area < 0 ? -1 : 1;
    for (py = miny; py < maxy; py++)
        for (px = minx; px < maxx; px++) {
            for (i = 0; i < 3; i++) {
                int32_t a = (i + 1) % 3, b = (i + 2) % 3;
                int64_t e = sign * cst_obj_edge(2*x[a], 2*y[a], 2*x[b], 2*y[b],
                    2*px + 1, 2*py + 1);
                int64_t dx = sign * (x[b] - x[a]), dy = sign * (y[b] - y[a]);
                if (e < 0 || (e == 0 && !(dy < 0 || (dy == 0 && dx > 0))))
                    break;
            }
            if (i == 3)
                return 1;
        }
    return 0;
}

static int cst_obj_project_position(const struct cst_obj_position *p,
    const int32_t lo[3], const int32_t hi[3], int64_t extent,
    int64_t point[3], struct i915_tkernel_3d_texture_mesh_vertex *vertex)
{
    int64_t cx, cy, cz, px, py, vx, vz;
    point[0] = (2LL * p->x - lo[0] - hi[0]) * 256LL / extent;
    point[1] = (2LL * p->y - lo[1] - hi[1]) * 256LL / extent;
    point[2] = (2LL * p->z - lo[2] - hi[2]) * 256LL / extent;
#if I915_GPU_OBJ_VIEW == 1
    vx = point[2]; vz = -point[0];
#elif I915_GPU_OBJ_VIEW == 2
    vx = -point[0]; vz = -point[2];
#elif I915_GPU_OBJ_VIEW == 3
    vx = -point[2]; vz = point[0];
#else
    vx = point[0]; vz = point[2];
#endif
    cx = (vx - vz) / 2;
    cy = point[1] + (vx + vz) / 4;
    cz = 1600 + (vx + vz) / 2;
    px = 512 + 800 * cx / cz;
    py = 512 - 800 * cy / cz;
    if (px < 0 || px > 1024 || py < 0 || py > 1024 || cz <= 256)
        return -1;
    vertex->x_q16_16 = (uint32_t)px * 4096U;
    vertex->y_q16_16 = (uint32_t)py * 4096U;
    vertex->z_q16_16 = (uint32_t)((cz - 256) * 65536 / cz);
    return 0;
}

static int cst_obj_project(struct cst_obj_model *model)
{
    int32_t lo[3], hi[3];
    int64_t extent = 0;
    uint32_t i, axis;
    if (model == NULL || model->position_count < 3U || model->source_index_count < 3U)
        return -1;
    if (model->source_indices[0] >= model->position_count)
        return -1;
    lo[0] = hi[0] = model->positions[model->source_indices[0]].x;
    lo[1] = hi[1] = model->positions[model->source_indices[0]].y;
    lo[2] = hi[2] = model->positions[model->source_indices[0]].z;
    for (i = 1U; i < model->source_index_count; i++) {
        const struct cst_obj_position *position;
        int32_t p[3];
        if (model->source_indices[i] >= model->position_count)
            return -1;
        position = &model->positions[model->source_indices[i]];
        p[0] = position->x; p[1] = position->y; p[2] = position->z;
        for (axis = 0U; axis < 3U; axis++) {
            if (p[axis] < lo[axis]) lo[axis] = p[axis];
            if (p[axis] > hi[axis]) hi[axis] = p[axis];
        }
    }
    for (axis = 0U; axis < 3U; axis++)
        if ((int64_t)hi[axis] - lo[axis] > extent)
            extent = (int64_t)hi[axis] - lo[axis];
    if (!extent)
        return -1;
    model->index_count = model->skipped_triangles = 0U;
    for (i = 0U; i < model->source_index_count; i += 3U) {
        struct i915_tkernel_3d_texture_mesh_vertex triangle[3];
        int64_t point[3][3], normal[3], a[3], b[3];
        uint32_t j;
#if !I915_GPU_OBJ_UV_TEXTURE_TEST && !I915_GPU_OBJ_MTL_COLOR_TEST
        uint32_t shade;
#endif
        if (model->quad_start[i]) {
            static const uint32_t offsets[4] = {0U, 1U, 2U, 5U};
            struct i915_tkernel_3d_texture_mesh_vertex quad[4];
            int64_t ignored[3];
            int positive = 0, negative = 0;
            for (j = 0U; j < 4U; j++)
                if (cst_obj_project_position(&model->positions[model->source_indices[i + offsets[j]]],
                        lo, hi, extent, ignored, &quad[j]) != 0)
                    return -1;
            for (j = 0U; j < 4U; j++) {
                uint32_t bindex = (j + 1U) % 4U, cindex = (j + 2U) % 4U;
                int64_t cross = cst_obj_edge((int32_t)quad[j].x_q16_16 / 4096,
                    (int32_t)quad[j].y_q16_16 / 4096,
                    (int32_t)quad[bindex].x_q16_16 / 4096,
                    (int32_t)quad[bindex].y_q16_16 / 4096,
                    (int32_t)quad[cindex].x_q16_16 / 4096,
                    (int32_t)quad[cindex].y_q16_16 / 4096);
                positive |= cross > 0;
                negative |= cross < 0;
            }
            if (positive && negative)
                return -1;
        }
        for (j = 0U; j < 3U; j++) {
            const struct cst_obj_position *p = &model->positions[model->source_indices[i+j]];
            if (cst_obj_project_position(p, lo, hi, extent, point[j], &triangle[j]) != 0)
                return -1;
        }
        for (axis = 0U; axis < 3U; axis++) {
            a[axis] = point[1][axis] - point[0][axis];
            b[axis] = point[2][axis] - point[0][axis];
        }
        normal[0] = a[1]*b[2] - a[2]*b[1];
        normal[1] = a[2]*b[0] - a[0]*b[2];
        normal[2] = a[0]*b[1] - a[1]*b[0];
        if ((!normal[0] && !normal[1] && !normal[2]) ||
            !cst_obj_triangle_visible(triangle)) {
            model->skipped_triangles++;
            continue;
        }
#if !I915_GPU_OBJ_UV_TEXTURE_TEST && !I915_GPU_OBJ_MTL_COLOR_TEST
        for (axis = 0U; axis < 3U; axis++)
            if (normal[axis] < 0) normal[axis] = -normal[axis];
        if (normal[1] && (normal[0] || normal[2]))
            shade = normal[0] >= normal[2] ? 0U : 2U;
        else
            shade = normal[1] >= normal[0] && normal[1] >= normal[2] ? 2U :
                normal[0] >= normal[2] ? 1U : 0U;
#endif
        for (j = 0U; j < 3U; j++) {
            uint32_t n = model->index_count++;
#if I915_GPU_OBJ_MTL_ATLAS_TEST
            const struct cst_obj_material *material =
                &model->materials[model->source_materials[i + j]];
            if (material->has_texture) {
                uint32_t uv = model->source_texcoords[i + j];
                if (uv == 0xffffU || !material->texture_width || !material->texture_height)
                    return -1;
                triangle[j].u_q16_16 = (int32_t)(
                    (material->atlas_x * 65536U +
                     (uint32_t)model->texcoords[uv][0] * material->texture_width) / 64U);
                triangle[j].v_q16_16 = (int32_t)(
                    (material->atlas_y * 65536U +
                     (uint32_t)model->texcoords[uv][1] * material->texture_height) / 64U);
            } else {
                triangle[j].u_q16_16 = (int32_t)((material->atlas_x * 65536U + 32768U) / 64U);
                triangle[j].v_q16_16 = (int32_t)((material->atlas_y * 65536U + 32768U) / 64U);
            }
#elif I915_GPU_OBJ_UV_TEXTURE_TEST
            uint32_t uv = model->source_texcoords[i + j];
            triangle[j].u_q16_16 = model->texcoords[uv][0];
            triangle[j].v_q16_16 = model->texcoords[uv][1];
#elif I915_GPU_OBJ_MTL_COLOR_TEST
            triangle[j].u_q16_16 =
                (int32_t)(model->source_materials[i + j] * 1024U + 512U);
            triangle[j].v_q16_16 = 32768;
#else
            triangle[j].u_q16_16 = shade == 1U ? 65536 : 0;
            triangle[j].v_q16_16 = shade == 2U ? 65536 : 0;
#endif
            model->vertices[n] = triangle[j];
            model->indices[n] = (uint16_t)n;
        }
    }
    return model->index_count ? 0 : -1;
}
