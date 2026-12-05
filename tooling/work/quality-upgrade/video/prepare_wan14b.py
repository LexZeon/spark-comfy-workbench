from pathlib import Path as _PublicPath
import os as _public_os
_spark_root = _PublicPath(_public_os.environ.get('SPARKAI_ROOT', _PublicPath.home() / 'AppData/Local/Programs/SparkAI'))

from pathlib import Path
import copy, json, uuid

WORK = Path(__file__).parent
ROOT = Path(str(_spark_root / 'ComfyUI'))
DEST = ROOT.parent / 'Creative-Workbench/quality-staging'
source = json.loads((WORK / 'wan14b-official-i2v.json').read_text(encoding='utf-8-sig'))

def remove_named_widgets(value):
    if isinstance(value, dict):
        value.pop('widgets_values_named', None)
        for child in value.values(): remove_named_widgets(child)
    elif isinstance(value, list):
        for child in value: remove_named_widgets(child)

official = source['definitions']['subgraphs'][0]
templates = {n['id']: n for n in official['nodes']}
templates.update({n['id']: n for n in source['nodes']})
positive = 'The small friendly robot in the reference image gently turns its head and raises one hand, realistic articulated movement, a slow cinematic camera push-in, consistent character and background, soft natural light, detailed materials, smooth continuous motion.'
negative = 'oversaturated, overexposed, static, blurry, low quality, subtitles, watermark, deformed face, extra limbs, distorted hands, motion artifacts, flicker, duplicate subjects'

def prompt(width=1280, height=720, frames=81, steps=40, prefix='quality-video/Wan22_A14B_FP16'):
    split = steps // 2
    return {
        '95': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'wan2.2_i2v_high_noise_14B_fp16.safetensors', 'weight_dtype': 'default'}},
        '96': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'wan2.2_i2v_low_noise_14B_fp16.safetensors', 'weight_dtype': 'default'}},
        '84': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'umt5_xxl_fp16.safetensors', 'type': 'wan', 'device': 'default'}},
        '90': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'wan_2.1_vae.safetensors'}},
        '97': {'class_type': 'LoadImage', 'inputs': {'image': 'SparkAI-quality-demo.png'}},
        '93': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['84', 0], 'text': positive}},
        '89': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['84', 0], 'text': negative}},
        '104': {'class_type': 'ModelSamplingSD3', 'inputs': {'model': ['95', 0], 'shift': 5.0}},
        '103': {'class_type': 'ModelSamplingSD3', 'inputs': {'model': ['96', 0], 'shift': 5.0}},
        '98': {'class_type': 'WanImageToVideo', 'inputs': {'positive': ['93', 0], 'negative': ['89', 0], 'vae': ['90', 0], 'start_image': ['97', 0], 'width': width, 'height': height, 'length': frames, 'batch_size': 1}},
        '86': {'class_type': 'KSamplerAdvanced', 'inputs': {'model': ['104', 0], 'positive': ['98', 0], 'negative': ['98', 1], 'latent_image': ['98', 2], 'add_noise': 'enable', 'noise_seed': 20261023, 'steps': steps, 'cfg': 3.5, 'sampler_name': 'euler', 'scheduler': 'simple', 'start_at_step': 0, 'end_at_step': split, 'return_with_leftover_noise': 'enable'}},
        '85': {'class_type': 'KSamplerAdvanced', 'inputs': {'model': ['103', 0], 'positive': ['98', 0], 'negative': ['98', 1], 'latent_image': ['86', 0], 'add_noise': 'disable', 'noise_seed': 0, 'steps': steps, 'cfg': 3.5, 'sampler_name': 'euler', 'scheduler': 'simple', 'start_at_step': split, 'end_at_step': steps, 'return_with_leftover_noise': 'disable'}},
        '87': {'class_type': 'VAEDecode', 'inputs': {'samples': ['85', 0], 'vae': ['90', 0]}},
        '94': {'class_type': 'CreateVideo', 'inputs': {'images': ['87', 0], 'fps': 16.0}},
        '108': {'class_type': 'SaveVideo', 'inputs': {'video': ['94', 0], 'filename_prefix': prefix, 'format': 'auto', 'format.codec': 'auto'}},
    }

quality = prompt()
widgets = {
    95: ['wan2.2_i2v_high_noise_14B_fp16.safetensors', 'default'],
    96: ['wan2.2_i2v_low_noise_14B_fp16.safetensors', 'default'],
    84: ['umt5_xxl_fp16.safetensors', 'wan', 'default'],
    90: ['wan_2.1_vae.safetensors'],
    97: ['SparkAI-quality-demo.png', 'image'],
    93: [positive], 89: [negative], 104: [5.0], 103: [5.0],
    98: [1280, 720, 81, 1],
    86: ['enable', 20261023, 'randomize', 40, 3.5, 'euler', 'simple', 0, 20, 'enable'],
    85: ['disable', 0, 'fixed', 40, 3.5, 'euler', 'simple', 20, 40, 'disable'],
    87: [], 94: [16, 'auto', 'sRGB', 'none'],
    108: ['quality-video/Wan22_A14B_FP16', 'auto', 'auto'],
}
positions = {95: [0, 0], 96: [0, 150], 84: [0, 300], 90: [0, 480], 97: [0, 620],
             93: [440, 0], 89: [440, 250], 98: [440, 520], 104: [930, 0], 103: [930, 140],
             86: [1240, 0], 85: [1610, 0], 87: [1980, 0], 94: [1980, 120], 108: [2300, 0]}
nodes = []
for order, (key, api_node) in enumerate(quality.items()):
    node = copy.deepcopy(templates[int(key)])
    node['mode'] = 0
    node['order'] = order
    node['pos'] = positions[int(key)]
    node['widgets_values'] = widgets[int(key)]
    node['inputs'] = [i for i in node.get('inputs', []) if 'widget' not in i]
    for inp in node['inputs']: inp['link'] = None
    for out in node.get('outputs', []): out['links'] = []
    if node['type'] in ('CLIPTextEncode',): node['size'] = [440, 200]
    if node['type'] == 'KSamplerAdvanced': node['size'] = [330, 340]
    nodes.append(node)
byid = {str(n['id']): n for n in nodes}
links = []
for target_id, api_node in quality.items():
    for name, value in api_node['inputs'].items():
        if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and value[0] in byid:
            origin_id, origin_slot = value
            inp = next(x for x in byid[target_id]['inputs'] if x['name'] == name)
            target_slot = byid[target_id]['inputs'].index(inp)
            link_id = len(links) + 1
            inp['link'] = link_id
            byid[origin_id]['outputs'][origin_slot]['links'].append(link_id)
            links.append([link_id, int(origin_id), origin_slot, int(target_id), target_slot, inp['type']])
for key in ('95', '96', '84', '90'):
    loader = byid[key]
    filename = loader['widgets_values'][0]
    folder = {'95': 'diffusion_models', '96': 'diffusion_models', '84': 'text_encoders', '90': 'vae'}[key]
    loader['properties']['models'] = [{'name': filename, 'directory': folder, 'url': 'https://huggingface.co/Comfy-Org/Wan-2.2/resolve/ee6f4a40737a995bf5818954cfce6d59443b0f04/split_files/' + folder + '/' + filename}]

note = 'Wan2.2 I2V-A14B FP16 quality preset\n\n1280 x 720, 81 frames, 16 fps (~5 seconds). 40 total steps, high-noise 0-20 and low-noise 20-40. CFG 3.5, shift 5. Full FP16 high/low models and UMT5, Wan2.1 VAE. No speed LoRA or 4-step distillation.\n\nChoose your image in Load Image, then describe motion and camera. Wan creates silent video; combine ACE-Step music during editing.\n\nDerived from official ComfyUI native Wan2.2 I2V workflow: https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_wan2_2_14B_i2v.json\nOfficial model configuration: https://github.com/Wan-Video/Wan2.2/blob/main/wan/configs/wan_i2v_A14B.py\n'
nodes.append({'id': 1000, 'type': 'MarkdownNote', 'pos': [930, 500], 'size': [700, 360], 'flags': {}, 'order': 15, 'mode': 0, 'inputs': [], 'outputs': [], 'properties': {}, 'widgets_values': [note]})
workflow = {'id': str(uuid.uuid4()), 'revision': 0, 'last_node_id': 1000, 'last_link_id': len(links), 'nodes': nodes, 'links': links,
            'groups': [], 'config': {}, 'extra': {'ds': {'scale': 0.5, 'offset': [50, 50]}, 'frontendVersion': '1.57.1'}, 'version': 0.4}
DEST.mkdir(parents=True, exist_ok=True)
filename = '15-高质量图片变视频（Wan14B）.json'
remove_named_widgets(workflow)
raw = json.dumps(workflow, indent=2, ensure_ascii=False)
(WORK / filename).write_text(raw, encoding='utf-8')
(DEST / filename).write_text(raw, encoding='utf-8')
(WORK / 'wan14b-quality-api.json').write_text(json.dumps(quality, indent=2), encoding='utf-8')
(WORK / 'wan14b-smoke-api.json').write_text(json.dumps(prompt(240, 144, 9, 8, 'quality-upgrade/Wan22_A14B_FP16_smoke'), indent=2), encoding='utf-8')
fallback = copy.deepcopy(workflow)
fallback['id'] = str(uuid.uuid4())
fallback_byid = {n['id']: n for n in fallback['nodes']}
fallback_byid[98]['widgets_values'] = [832, 480, 81, 1]
fallback_byid[108]['widgets_values'] = ['quality-video/Wan22_A14B_FP16_480p', 'auto', 'auto']
fallback_byid[1000]['widgets_values'] = [note.replace('1280 x 720', '832 x 480') + '\n480p alternative using the same full-precision models and 40-step quality sampling.\n']
fallback_name = '16-省内存图片变视频（Wan14B）.json'
remove_named_widgets(fallback)
fallback_raw = json.dumps(fallback, indent=2, ensure_ascii=False)
(WORK / fallback_name).write_text(fallback_raw, encoding='utf-8')
(DEST / fallback_name).write_text(fallback_raw, encoding='utf-8')
(WORK / 'wan14b-480p-api.json').write_text(json.dumps(prompt(832, 480, 81, 40, 'quality-video/Wan22_A14B_FP16_480p'), indent=2), encoding='utf-8')
print(DEST / filename)
print('Quality: 1280x720, 81 frames @16fps, 40 steps. Smoke: 240x144, 9 frames, 8 steps.')
