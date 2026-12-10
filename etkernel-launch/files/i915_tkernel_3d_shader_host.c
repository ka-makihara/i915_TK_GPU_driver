/* Host-only Mesa 24.3.0 compiler client; never included by the T-Kernel build. */
#include <errno.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "compiler/nir/nir_builder.h"
#include "brw_compiler.h"
#include "brw_disasm.h"
#include "brw_eu.h"
#include "brw_nir.h"
#include "dev/intel_debug.h"
#include "dev/intel_device_info.h"
#include "util/ralloc.h"

static void
compiler_log(void *data, unsigned *id, const char *format, ...)
{
   (void)data;
   (void)id;
   va_list arguments;
   va_start(arguments, format);
   vfprintf(stderr, format, arguments);
   va_end(arguments);
}

static void
fail(const char *message)
{
   fprintf(stderr, "offline shader: %s\n", message);
   exit(EXIT_FAILURE);
}

static FILE *
open_output(const char *directory, const char *name)
{
   char path[4096];
   int length = snprintf(path, sizeof(path), "%s/%s", directory, name);
   if (length < 0 || (size_t)length >= sizeof(path))
      fail("output path too long");
   FILE *file = fopen(path, "wx");
   if (!file) {
      fprintf(stderr, "%s: %s\n", path, strerror(errno));
      fail("cannot create output");
   }
   return file;
}

static void
close_output(FILE *file)
{
   int failed = ferror(file);
   if (fclose(file) != 0 || failed)
      fail("output write failed");
}

static nir_shader *
make_shader(const struct brw_compiler *compiler, gl_shader_stage stage,
            bool vertex_color, bool constant_half, bool noperspective,
            bool msaa2_average_resolve, bool sampled_texture)
{
   nir_builder b = nir_builder_init_simple_shader(
      stage, compiler->nir_options[stage], "tkernel_triangle");
   nir_variable *output = nir_variable_create(
      b.shader, nir_var_shader_out, glsl_vec4_type(), "output");
   if (stage == MESA_SHADER_VERTEX) {
      nir_variable *input = nir_variable_create(
         b.shader, nir_var_shader_in, glsl_vec4_type(), "clip_position");
      input->data.location = VERT_ATTRIB_GENERIC0;
      output->data.location = VARYING_SLOT_POS;
      nir_store_var(&b, output, nir_load_var(&b, input), 0xf);
      if (vertex_color || sampled_texture) {
         nir_variable *color_input = nir_variable_create(
            b.shader, nir_var_shader_in, glsl_vec4_type(), "vertex_color");
         nir_variable *color_output = nir_variable_create(
            b.shader, nir_var_shader_out, glsl_vec4_type(), "interpolated_color");
         color_input->data.location = VERT_ATTRIB_GENERIC1;
         color_output->data.location = VARYING_SLOT_COL0;
         nir_store_var(&b, color_output, nir_load_var(&b, color_input), 0xf);
      }
   } else {
      output->data.location = FRAG_RESULT_DATA0;
      if (msaa2_average_resolve) {
         const struct glsl_type *sampler_type =
            glsl_sampler_type(GLSL_SAMPLER_DIM_MS, false, false, GLSL_TYPE_FLOAT);
         nir_variable *sampler = nir_variable_create(
            b.shader, nir_var_uniform, sampler_type, "msaa_source");
         sampler->data.descriptor_set = 0;
         /* RT0 occupies binding table entry 0; the MSAA texture uses entry 1. */
         sampler->data.binding = 1;
         b.shader->info.fs.origin_upper_left = true;

         nir_deref_instr *sampler_deref = nir_build_deref_var(&b, sampler);
         nir_def *coord = nir_trim_vector(&b, nir_load_frag_coord(&b), 2);
         coord = nir_f2i32(&b, coord);
         /* The source surface has no MCS auxiliary allocation. */
         nir_def *mcs = nir_imm_zero(&b, 4, 32);
         nir_def *sample0 = nir_txf_ms_deref(
            &b, sampler_deref, coord, nir_imm_int(&b, 0));
         nir_tex_instr_add_src(nir_instr_as_tex(sample0->parent_instr),
                               nir_tex_src_ms_mcs_intel, mcs);
         nir_def *sample1 = nir_txf_ms_deref(
            &b, sampler_deref, coord, nir_imm_int(&b, 1));
         nir_tex_instr_add_src(nir_instr_as_tex(sample1->parent_instr),
                               nir_tex_src_ms_mcs_intel, mcs);
         nir_def *average = nir_fmul_imm(&b, nir_fadd(&b, sample0, sample1), 0.5f);
         nir_store_var(&b, output, average, 0xf);
      } else if (sampled_texture) {
         nir_variable *uv = nir_variable_create(
            b.shader, nir_var_shader_in, glsl_vec4_type(), "texture_uv");
         uv->data.location = VARYING_SLOT_COL0;
         const struct glsl_type *sampler_type =
            glsl_sampler_type(GLSL_SAMPLER_DIM_2D, false, false, GLSL_TYPE_FLOAT);
         nir_variable *sampler = nir_variable_create(
            b.shader, nir_var_uniform, sampler_type, "texture_source");
         sampler->data.descriptor_set = 0;
         sampler->data.binding = 1;
         nir_deref_instr *deref = nir_build_deref_var(&b, sampler);
         nir_def *coord = nir_trim_vector(&b, nir_load_var(&b, uv), 2);
         nir_store_var(&b, output, nir_txl_deref(
            &b, deref, deref, coord, nir_imm_float(&b, 0.0f)), 0xf);
      } else if (vertex_color) {
         nir_variable *color_input = nir_variable_create(
            b.shader, nir_var_shader_in, glsl_vec4_type(), "interpolated_color");
         color_input->data.location = VARYING_SLOT_COL0;
         if (noperspective)
            color_input->data.interpolation = INTERP_MODE_NOPERSPECTIVE;
         nir_store_var(&b, output, nir_load_var(&b, color_input), 0xf);
      } else if (constant_half) {
         nir_store_var(&b, output, nir_imm_vec4(&b, 0.5, 0, 0, 1), 0xf);
      } else {
         nir_store_var(&b, output, nir_imm_vec4(&b, 1, 0, 0, 1), 0xf);
      }
   }
   struct brw_nir_compiler_opts opts = {0};
   if (msaa2_average_resolve || sampled_texture)
      nir_lower_samplers(b.shader);
   brw_preprocess_nir(compiler, b.shader, &opts);
   nir_shader_gather_info(b.shader, nir_shader_get_entrypoint(b.shader));
   nir_validate_shader(b.shader, "offline shader preprocessing");
   return b.shader;
}

static void
check_program(const struct brw_stage_prog_data *data)
{
   if (!data->program_size || data->program_size % 8 ||
       data->total_scratch || data->total_shared || data->nr_params ||
       data->num_relocs || data->const_data_size || data->has_ubo_pull)
      fail("shader exceeds the no-scratch/no-resource fixed profile");
}

struct kernel_range {
   unsigned simd, offset, end, grf_start;
};

static unsigned
kernel_end(const struct brw_isa_info *isa, const unsigned *program,
           unsigned start, unsigned limit)
{
   const unsigned char *bytes = (const unsigned char *)program;
   for (unsigned offset = start; offset + 8 <= limit;) {
      brw_inst inst = {0};
      memcpy(&inst, bytes + offset, 8);
      if (brw_inst_cmpt_control(isa->devinfo, &inst)) {
         brw_compact_inst compact;
         memcpy(&compact, bytes + offset, 8);
         brw_uncompact_instruction(isa, &inst, &compact);
         offset += 8;
      } else {
         if (offset + 16 > limit)
            fail("truncated EU instruction");
         memcpy(&inst, bytes + offset, 16);
         offset += 16;
      }
      enum opcode opcode = brw_inst_opcode(isa, &inst);
      if ((opcode == BRW_OPCODE_SEND || opcode == BRW_OPCODE_SENDC) &&
          brw_inst_eot(isa->devinfo, &inst))
         return offset;
   }
   fail("kernel has no bounded end-of-thread SEND");
   return 0;
}

static void
write_program(const char *directory, const char *binary_name,
              const char *assembly_name, const struct brw_isa_info *isa,
              const unsigned *program, const struct brw_stage_prog_data *data,
              struct kernel_range *kernels, unsigned count)
{
   check_program(data);
   for (unsigned i = 0; i < count; i++) {
      unsigned limit = i + 1 < count ? kernels[i + 1].offset : data->program_size;
      if (kernels[i].offset >= limit || limit > data->program_size)
         fail("invalid kernel extent");
      kernels[i].end = kernel_end(isa, program, kernels[i].offset, limit);
      if (!brw_validate_instructions(isa, program, kernels[i].offset,
                                    kernels[i].end, NULL))
         fail("Mesa EU instruction validation failed");
   }
   FILE *file = open_output(directory, binary_name);
   if (fwrite(program, 1, data->program_size, file) != data->program_size)
      fail("binary write failed");
   close_output(file);
   file = open_output(directory, assembly_name);
   for (unsigned i = 0; i < count; i++) {
      fprintf(file, "SIMD%u offset=%u size=%u grf_start=%u\n",
              kernels[i].simd, kernels[i].offset,
              kernels[i].end - kernels[i].offset, kernels[i].grf_start);
      brw_disassemble_with_labels(isa, program, kernels[i].offset, kernels[i].end, file);
   }
   close_output(file);
}

static void
write_kernels(FILE *file, const struct kernel_range *kernels, unsigned count)
{
   fprintf(file, ",\"kernels\":[");
   for (unsigned i = 0; i < count; i++)
      fprintf(file, "%s{\"simd\":%u,\"offset\":%u,\"size\":%u,\"grf_start\":%u}",
              i ? "," : "", kernels[i].simd, kernels[i].offset,
              kernels[i].end - kernels[i].offset, kernels[i].grf_start);
   fprintf(file, "]");
}

static void
write_stage(FILE *file, const struct brw_stage_prog_data *data)
{
   fprintf(file,
           "\"program_size\":%u,\"scratch_bytes_per_thread\":%u,"
           "\"shared_bytes\":%u,\"nr_params\":%u,\"num_relocs\":%u,"
           "\"const_data_size\":%u,\"curb_read_length\":%u,"
           "\"dispatch_grf_start_reg\":%u",
           data->program_size, data->total_scratch, data->total_shared,
           data->nr_params, data->num_relocs, data->const_data_size,
           data->curb_read_length, data->dispatch_grf_start_reg);
}

int
main(int argc, char **argv)
{
   if (argc < 2 || argc > 3)
      fail("usage: i915_tkernel_3d_shader_host NEW_OUTPUT_DIRECTORY [vertex-color|vertex-color-noperspective|constant-half|msaa2-average-resolve|sampled-texture]");
   bool noperspective = argc == 3 && strcmp(argv[2], "vertex-color-noperspective") == 0;
   bool vertex_color = noperspective || (argc == 3 && strcmp(argv[2], "vertex-color") == 0);
   bool constant_half = argc == 3 && strcmp(argv[2], "constant-half") == 0;
   bool msaa2_average_resolve =
      argc == 3 && strcmp(argv[2], "msaa2-average-resolve") == 0;
   bool sampled_texture = argc == 3 && strcmp(argv[2], "sampled-texture") == 0;
   if (argc == 3 && !vertex_color && !constant_half && !msaa2_average_resolve &&
       !sampled_texture)
      fail("unsupported shader profile");
   if (strcmp(PACKAGE_VERSION, "24.3.0"))
      fail("this compiler client requires Mesa 24.3.0");
   extern char **environ;
   for (char **entry = environ; *entry; entry++) {
      if (!strncmp(*entry, "INTEL_", 6) || !strncmp(*entry, "MESA_", 5))
         fail("unset INTEL_* and MESA_* environment overrides");
   }
   process_intel_debug_variable();
   struct intel_device_info devinfo;
   if (!intel_get_device_info_from_pci_id(0x46d2, &devinfo) ||
       devinfo.ver != 12 || devinfo.verx10 != 120 || !devinfo.is_adl_n)
      fail("Mesa device table does not match ADL-N 8086:46d2 / Gen12.0");
   void *context = ralloc_context(NULL);
   if (!context)
      fail("cannot allocate compiler context");
   glsl_type_singleton_init_or_ref();
   struct brw_compiler *compiler = brw_compiler_create(context, &devinfo);
   if (!compiler)
      fail("cannot create compiler");
   compiler->shader_debug_log = compiler_log;
   compiler->shader_perf_log = compiler_log;
   nir_shader *vs = make_shader(compiler, MESA_SHADER_VERTEX, vertex_color,
                                false, false, false, sampled_texture);
   nir_shader *ps = make_shader(compiler, MESA_SHADER_FRAGMENT, vertex_color,
                                constant_half, noperspective,
                                msaa2_average_resolve, sampled_texture);
   struct brw_vs_prog_data vs_data = {0};
   struct brw_wm_prog_data ps_data = {0};
   struct brw_vs_prog_key vs_key = {0};
   struct brw_wm_prog_key ps_key = {0};
   struct brw_compile_stats vs_stats = {0}, ps_stats[3] = {0};
   brw_compute_vue_map(&devinfo, &vs_data.base.vue_map,
                       vs->info.outputs_written, vs->info.separate_shader, 1);
   struct brw_compile_vs_params vs_params = {
      .base = {.mem_ctx = context, .nir = vs, .stats = &vs_stats},
      .key = &vs_key, .prog_data = &vs_data,
   };
   const unsigned *vs_program = brw_compile_vs(compiler, &vs_params);
   if (!vs_program)
      fail(vs_params.base.error_str ? vs_params.base.error_str : "VS compile failed");
   brw_nir_lower_fs_outputs(ps);
   ps_key.nr_color_regions = 1;
   ps_key.color_outputs_valid = 1;
   struct brw_compile_fs_params ps_params = {
      .base = {.mem_ctx = context, .nir = ps, .stats = ps_stats},
      .key = &ps_key, .prog_data = &ps_data,
      .vue_map = &vs_data.base.vue_map,
      .max_polygons = 1,
      .allow_spilling = false,
   };
   const unsigned *ps_program = brw_compile_fs(compiler, &ps_params);
   if (!ps_program)
      fail(ps_params.base.error_str ? ps_params.base.error_str : "PS compile failed");
   check_program(&vs_data.base.base);
   check_program(&ps_data.base);
   if (!ps_data.dispatch_8 && !ps_data.dispatch_16 && !ps_data.dispatch_32)
      fail("no PS dispatch variant generated");
   if (mkdir(argv[1], 0700) != 0) {
      fprintf(stderr, "%s: %s\n", argv[1], strerror(errno));
      fail("output directory must be new");
   }
   struct brw_isa_info isa;
   brw_init_isa_info(&isa, &devinfo);
   struct kernel_range vs_kernel = {8, 0, 0, vs_data.base.base.dispatch_grf_start_reg};
   struct kernel_range ps_kernels[3];
   unsigned ps_count = 0;
   if (ps_data.dispatch_8)
      ps_kernels[ps_count++] = (struct kernel_range){8, 0, 0, ps_data.base.dispatch_grf_start_reg};
   if (ps_data.dispatch_16)
      ps_kernels[ps_count++] = (struct kernel_range){16, ps_data.prog_offset_16, 0, ps_data.dispatch_grf_start_reg_16};
   if (ps_data.dispatch_32)
      ps_kernels[ps_count++] = (struct kernel_range){32, ps_data.prog_offset_32, 0, ps_data.dispatch_grf_start_reg_32};
   write_program(argv[1], "vs.bin", "vs.asm", &isa, vs_program,
                 &vs_data.base.base, &vs_kernel, 1);
   write_program(argv[1], "ps.bin", "ps.asm", &isa, ps_program,
                 &ps_data.base, ps_kernels, ps_count);
   FILE *file = open_output(argv[1], "metadata.json");
   char device_sha1[41];
   brw_device_sha1(device_sha1, &devinfo);
   fprintf(file,
           "{\"schema_version\":1,\"mesa_version\":\"24.3.0\","
           "\"profile\":\"%s\","
           "\"gpu_access\":false,\"execution_permitted\":false,"
           "\"missing_dependencies\":63,"
           "\"device\":{\"pci_id\":18130,\"ver\":%u,\"verx10\":%u,"
           "\"is_adl_n\":true,\"source\":\"pci-id-table-not-runtime\","
           "\"compiler_sha1\":\"%s\",\"compiler_config\":\"%016" PRIx64 "\","
           "\"max_vs_threads\":%u,\"max_threads_per_psd\":%u},\"vs\":{",
           noperspective ? "clip-float4-position-and-color-vs_noperspective-color-ps" :
           vertex_color ? "clip-float4-position-and-color-vs_interpolated-color-ps" :
           msaa2_average_resolve ? "clip-float4-vs_msaa2-average-resolve-ps" :
           sampled_texture ? "clip-float4-position-and-uv-vs_sampled-texture-ps" :
           constant_half ? "clip-float4-vs_constant-half-red-ps" :
                           "clip-float4-vs_constant-red-ps",
           devinfo.ver, devinfo.verx10, device_sha1,
           brw_get_compiler_config_value(compiler),
           devinfo.max_vs_threads, devinfo.max_threads_per_psd);
   write_stage(file, &vs_data.base.base);
   write_kernels(file, &vs_kernel, 1);
   fprintf(file,
           ",\"inputs_read\":\"%016" PRIx64 "\",\"nr_attribute_slots\":%u,"
           "\"urb_read_length\":%u,\"urb_entry_size\":%u,\"dispatch_mode\":%u,"
           "\"max_live_registers\":%u,\"vue_num_slots\":%d,\"position_slot\":%d,"
           "\"vue_slot_to_varying\":[",
           vs_data.inputs_read, vs_data.nr_attribute_slots,
           vs_data.base.urb_read_length, vs_data.base.urb_entry_size,
           vs_data.base.dispatch_mode, vs_stats.max_live_registers,
           vs_data.base.vue_map.num_slots,
           vs_data.base.vue_map.varying_to_slot[VARYING_SLOT_POS]);
   for (int i = 0; i < vs_data.base.vue_map.num_slots; i++)
      fprintf(file, "%s%d", i ? "," : "", vs_data.base.vue_map.slot_to_varying[i]);
   fprintf(file, "]},\"ps\":{");
   write_stage(file, &ps_data.base);
   write_kernels(file, ps_kernels, ps_count);
   fprintf(file,
           ",\"pulls_bary\":%s,\"computed_stencil\":%s,"
           "\"uses_sample_offsets\":%s,\"uses_npc_bary_coefficients\":%s,"
           "\"uses_pc_bary_coefficients\":%s,\"uses_depth_w_coefficients\":%s,"
           "\"coarse_pixel_dispatch\":%u",
           ps_data.pulls_bary ? "true" : "false",
           ps_data.computed_stencil ? "true" : "false",
           ps_data.uses_sample_offsets ? "true" : "false",
           ps_data.uses_npc_bary_coefficients ? "true" : "false",
           ps_data.uses_pc_bary_coefficients ? "true" : "false",
           ps_data.uses_depth_w_coefficients ? "true" : "false",
           ps_data.coarse_pixel_dispatch);
   fprintf(file,
           ",\"dispatch_8\":%s,\"dispatch_16\":%s,\"dispatch_32\":%s,"
           "\"prog_offset_16\":%u,\"prog_offset_32\":%u,"
           "\"dispatch_grf_start_reg_16\":%u,\"dispatch_grf_start_reg_32\":%u,"
           "\"num_varying_inputs\":%u,\"barycentric_interp_modes\":%u,"
           "\"uses_kill\":%s,\"computed_depth_mode\":%u,"
           "\"uses_src_depth\":%s,\"uses_src_w\":%s,"
           "\"uses_omask\":%s,\"per_sample_dispatch\":%u,\"dispatch_multi\":%u,"
           "\"framebuffer_samples\":1",
           ps_data.dispatch_8 ? "true" : "false",
           ps_data.dispatch_16 ? "true" : "false",
           ps_data.dispatch_32 ? "true" : "false",
           ps_data.prog_offset_16, ps_data.prog_offset_32,
           ps_data.dispatch_grf_start_reg_16, ps_data.dispatch_grf_start_reg_32,
           ps_data.num_varying_inputs, ps_data.barycentric_interp_modes,
           ps_data.uses_kill ? "true" : "false", ps_data.computed_depth_mode,
           ps_data.uses_src_depth ? "true" : "false",
           ps_data.uses_src_w ? "true" : "false",
           ps_data.uses_omask ? "true" : "false", ps_data.persample_dispatch,
           ps_data.dispatch_multi);
   if (msaa2_average_resolve)
      fprintf(file,
              "},\"source_texture_count\":1,\"source_sample_count\":2,"
              "\"source_sample_indices\":[0,1],"
              "\"destination_sample_count\":1,"
              "\"binding_table_entry_count\":2,\"sampler_count\":0,"
              "\"resolve_mode\":\"arithmetic-average\"}\n");
   else if (sampled_texture)
      fprintf(file,
              ",\"binding_table_entry_count\":2,\"sampler_count\":2,"
              "\"texture_binding\":1,\"sampler_index\":1}}\n");
   else
      fprintf(file,
              ",\"binding_table_entry_count\":1,\"sampler_count\":0,"
              "\"framebuffer_samples\":1}}\n");
   close_output(file);
   ralloc_free(vs);
   ralloc_free(ps);
   ralloc_free(context);
   glsl_type_singleton_decref();
   return EXIT_SUCCESS;
}
