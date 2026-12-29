"""参数源为 workart、preview/render、project/picking、project/limits 和 protocol/lighting。
旧版 viewport_* 与 blender_* 继续使用各自入口的定义，坐标和角度单位不混用。
"""
if __package__:
    from .contracts import T,V,O,B,I,N,ID,IDS,A
else:
    from contracts import T,V,O,B,I,N,ID,IDS,A

def enum(words,**more):return dict(T,enum=words.split(),**more)
def array(item,n=0,**more):return dict(A,items=item,minItems=n,**more)
def obj(props,*required,**more):
    return dict(O,properties=props,required=list(required),additionalProperties=False,**more)
def interval(start,end,kind=N,**more):return dict(kind,minimum=start,maximum=end,**more)

index=dict(I,minimum=0)
nonnegative=dict(N,minimum=0)
positive=dict(N,exclusiveMinimum=0)
pair=array(N,2,maxItems=2)
point=array(interval(0,1),2,maxItems=2,description='截图左上角为 0,0，右下角为 1,1')
triple=array(N,3,maxItems=3)
matrix=array(triple,3,maxItems=3,description='Blender 相机局部到世界的右手正交矩阵，行序')
view=enum('正面 侧面 背面 底面 人眼 斜前 俯视 人眼正面 背面透视 檐底仰视 斜上透视',description='末四种为旧工作台的检查机位，按原来的视野角取景，不自动拉远')
camera=obj(dict(location=V,target=V,shift_x=N,shift_y=N,rotation=dict(triple,description='XYZ 欧拉角，弧度'),
    rotation_matrix=matrix,ortho_scale=dict(type=['number','null'],exclusiveMinimum=0,description='正交图宽度，透视用 null'),
    lens=interval(1,5000,description='焦距 mm，横向传感器 36 mm'),clip_start=positive,clip_end=positive,
    width=dict(I,minimum=1),height=dict(I,minimum=1)),'location',
    description='可原样传 look.cameras 中一个机位或 align_reference.camera。自定位置还需 target、rotation 或 rotation_matrix')
render_fields=dict(samples=interval(1,4096,I),width=interval(256,4096,I),height=interval(4,4096,I),
    path=dict(T,description='source=gia 时使用的已核验文件'),sky=dict(ID,description='天色名称、原稿 uid 或文件内数字 guid'),
    hour=interval(0,24,description='气氛试光时覆盖天色时刻'),eye_height=interval(.01,20,description='人眼机位相对地面高度，米'),ground_z=N)
conditions=dict(O,description='提供适用条件，省略项保留为待检查',properties=dict(
    wall_thickness_m=nonnegative,wall_luminance=interval(0,1),is_far_background_only=B,
    role=T,allow_palette_edit=B,color_only_brief=B,locked_occluder=B,locked_palette=B,monochrome=B,
    mixed_sources=B,walkway_width_m=nonnegative,clear_span_m=nonnegative,region=dict(T,description='地区键，如 liyue'),
    intentional_clutter=B,minimalist_gallery=B,intentional_emissive_sign=B,intentional_corner_reveal=B,deliberate_reveal=B))
audit=dict(conditions,description='画面检查的采样密度、角色和例外',properties=dict(conditions['properties'],
    samples=interval(16,512,I,description='遮挡检测的长边采样数，默认 144，焦点采样过少会再加密'),
    roles=dict(O,additionalProperties=T,description='按零件 id 指定 window、wall、roof、trim、plinth 等角色'),
    intentional_repetition=B,repeat_exceptions=array(T),expected_assemblies=dict(I,minimum=1),max_findings=dict(I,minimum=1)))
line=dict(I,minimum=1)
field=dict(T,maxLength=1024,minLength=1)
memo=dict.fromkeys(('goal','chosen','edits','locks','issues','next'),dict(T,maxLength=2000))
memo.update(references=array(obj(dict(path=field,source=field,part=field,purpose=field),'path','source','part','purpose'),maxItems=100),
    preferences=array(obj(dict(part=field,like=B,reason=field,confirmed=dict(B,enum=[True])),'part','like','reason','confirmed'),maxItems=100))
art=dict(
    painting=dict(path=dict(T,description='当前工作区的图片。ellipses 模式可填原图或折画清单 JSON，支持 type 16 与局部裁切图层'),
        mode=enum('flat sign lines fold ellipses raster',description='平铺原色、独立招牌逐层、骨架细条、图片折画、椭圆清单折画、MiliastraTools 像素栅格'),
        group=T,position=V,budget=interval(1,16000,I,description='本次新增实物上限，默认 999，超出不删小件'),
        options=obj(dict(rotation=triple,canvas_height=positive,grid_cm=B,
            empty_root=dict(B,description='以图案原点建立独立空根，可在组装稿中整体移动旋转'),
            backing_collision=enum('off native native_and_climb',description='仅线稿白板的碰撞与攀爬'),
            cache_plan=dict(B,description='保存或复用 MiliastraTools 栅格计划。图像、参数或算法变化时失效'),
            block=enum('front cube',description='像素栅格选择工作区 assets/命名空间/models/ 下的模型 JSON。正面首帧或六面立体图案'),
            block_manifest=dict(T,minLength=1,description='Mineshin 的 tints 清单或含 assets 的清单'),
            bottom_step=enum('auto 1 2 4 8 16',description='仅六面图的底面降采样步长，auto 为超预算时逐步试'),
            flatten_alpha=dict(T,pattern='^#[0-9a-fA-F]{6}$',description='旧折画半透明层按指定底色逐像素合成实色。保留原清单'),
            rect_mode=enum('safe-overdraw fast-overdraw exact nested pixel-perfect',description='招牌和折画可用 pixel-perfect，按原版图片转图元新版的颜色顺序尝试覆盖，无需 rect_config。需要 Node'),
            collision_mode=enum('off native native_and_climb',default='off',description='静态画片分别无碰撞、碰撞、碰撞且可攀爬。分组装饰物不能代替独立碰撞体'),
            primitive=enum('box sphere plane tri_prism pent_prism tri_pyramid pent_pyramid cylinder cone wire_box wire_cylinder',description='像素栅格或线稿的单件形状。非实心矩形会改变画面'),
            raster=obj(dict(max_pixels=interval(1,4194304,I,default=4096),max_width_px=dict(I,minimum=1),max_height_px=dict(I,minimum=1),
                alpha_threshold=interval(1,256,I,default=1,description='保留 alpha 大于等于阈值的像素，输出为实色'),
                palette_enabled=B,palette_colors=interval(2,256,I,default=64),
                merge_rectangles=B,merge_color_mode=enum('exact seed dynamic_mean range',default='range'),
                color_tolerance=interval(0,255,I),include_alpha_in_color_distance=B,
                auto_background=B,background_rgb=array(interval(0,255,I),3,maxItems=3),background_tolerance=interval(0,255,I),
                resample_mode=enum('nearest box bilinear bicubic lanczos',default='lanczos'),
                scan_strategy=enum('horizontal_first vertical_first best_of_both',default='best_of_both')),
                description='像素栅格专用。自动背景取边界可见众数，指定 RGB 时关闭自动背景。protect 作用于缩图后的画幅'),
            native_fit=obj(dict(engine=enum('auto gaussian classic outline'),iterations=interval(1,100000,I),
                       count=interval(1,10000,I),resolution=interval(32,4096,I),primitive_size=interval(3,200,I)),
                       description='图片转图元的高斯、轮廓、旧单族和自动路线，用原候选引导三维实片。与 splat 二选一'),
            splat=obj(dict(iterations=dict(I,minimum=1,default=3000),resolution=dict(I,minimum=32,default=512),
                reuse=dict(T,minLength=1,description='本机 mw_splat IR JSON、工坊工程 JSON 或原项目 current.cbor，搭配原参考图续训'),
                blur_map=dict(T,minLength=1,description='原始画幅等大的灰度 PNG，按像素施加高斯模糊'),
                blur_max=interval(1,65535,I),
                count=dict(I,minimum=1),redistribute_every=dict(I,minimum=0,default=50),refine_steps=index,
                anneal_to=interval(0,1,default=.1),fixed_scale=B,
                lr=obj(dict.fromkeys(('position','size','rotation','color','alpha','scale'),nonnegative))),
                description='仅椭圆原图。用软边拟合引导实色图元，保留二维参数。需要 Node。0 间隔关闭重分配。'),
            rect_config=obj(dict(maxMergePasses=index,maxOverdrawRatio=positive,safeTimeSeconds=interval(.01,300),
                underpaintMaxBBoxRatio=positive,underpaintMinComponentPixels=index,underpaintMinSavings=index,
                underpaintBeamWidth=dict(I,minimum=1),underpaintBeamCandidates=dict(I,minimum=1),
                stage1Passes=index,stage1Ratio=positive,stage2Passes=index,stage2Ratio=positive)),mask=T,candidates=dict(I,minimum=1),seed=interval(0,4294967295,I),refine_passes=dict(index,default=1,description='椭圆原图默认精修一轮，快速模式传 0'),
            allowed_shapes=array(enum('circle rect triangle'),1,maxItems=3,uniqueItems=True),detail_scale=interval(.25,1),
            auto_mask=B,min_coverage=interval(0,1),max_rmse=interval(0,255),fit_plane=enum('flat fold'),
            canvas_width=positive,thickness=positive,layer_spacing=positive,
            background=dict(T,pattern='^#[0-9a-fA-F]{6}$'),background_tolerance=interval(0,255,I),
            exclude=array(array(index,4,maxItems=4)),protect_curves=array(pair),exclude_curves=array(pair),
            protect_paths=array(array(point,1)),exclude_paths=array(array(point,1)),curve_radius=nonnegative,
            curve_min_length=nonnegative,component_min_pixels=dict(I,minimum=1),ribbon=B,
            ribbon_config=obj(dict(refine=B,target_height_m=positive,long_axis=enum('X Z'),auto_thin_wide_lines=B,wide_line_search_radius=interval(0,8,I),
                width_variation_tolerance=positive,straightness_tolerance_px=nonnegative,joint_overlap_px=nonnegative,
                minimum_length_px=nonnegative,width_scale=positive,minimum_width_px=positive,
                max_primitives=dict(I,minimum=1),residual_min_area_px=dict(I,minimum=1),
                target_miss_ratio=interval(0,1),budget_slack_ratio=interval(0,1),coverage_rescue_ratio=interval(0,1))),
            long_edge=dict(I,minimum=1,description='明确指定时才缩采样长边，默认全图'),
            crop=array(index,4,maxItems=4,description='左上 x y 右下 x y，右下不含'),
            alpha_threshold=interval(1,255,I,description='半透明像素按此值二分，部分透明的招牌须明确指定'),
            protect=array(array(index,4,maxItems=4),description='采样图保护框，左上角起算，右下不含'),
            coarse=dict(B,description='按 2×2 取样，仅适用偶数长宽和独立画片，会保护指定框与细线'),
            fold_y=positive,elevation_deg=dict(N,exclusiveMinimum=0,exclusiveMaximum=90,description='折画的正交观察仰角'),
            ink=enum('auto dark light edge color alpha',description='线稿明暗极性、边缘算子、选色或透明轮廓'),
            operator=enum('Canny Scharr Sobel Prewitt Laplacian'),threshold=interval(0,255,I),
            edge_engine=enum('opencv legacy',description='ink=edge 默认 OpenCV。legacy 为旧工坊近似提线，弱边可能放大，不能使用 edge_params'),
            edge_params=obj(dict(low_threshold=interval(0,255,I),high_threshold=interval(0,255,I),
                aperture_size=dict(I,enum=[3,5,7],description='Canny 的内部梯度核，默认 3'),
                kernel_size=dict(I,enum=[1,3,5,7],description='Sobel 或 Laplacian 卷积核，默认 3'),
                threshold=interval(0,255,I,description='除 Canny 外的算子响应阈值')),
                description='Canny 用低、高阈值和 aperture_size。Sobel、Laplacian 用 threshold 和 kernel_size。Scharr、Prewitt 仅用 threshold'),
            low=interval(0,255,I),high=interval(0,255,I),blur=interval(1,31,I),close=interval(0,12,I),
            pick=dict(T,pattern='^#[0-9a-fA-F]{6}$'),tolerance=interval(0,255,I),
            stroke=dict(positive,description='骨架条宽度，米，默认一像素对应的宽度'),
            color=dict(T,pattern='^#[0-9a-fA-F]{6}$'),epsilon=nonnegative,min_length=nonnegative,backing=B))),
    art_query=dict(question=dict(T,maxLength=1000,description='中文问题、原文片段、色号或编号，空白浏览目录'),
        document=dict(T,description='sources 或 related 中完整的资料键，可读原文、示例和原图，不运行示例'),
        start=dict(line,description='原文从 1 起，长文按 document.next_start 续读'),lines=dict(line,description='最多读取行数，缺省整篇，超长自动分页'),
        image_offset=dict(index,description='配图从 0 起，按 next_image_offset 继续取原图'),
        limit=interval(1,50,I,description='每页原始资料数'),offset=dict(index,description='从第几份原始资料开始，从 0 起'),context=conditions),
    notes=dict(changes=obj(memo,description='不传 changes 时读备忘。仅更新传入的字段。图片和作者偏好整列替换，空列表清空')),
    look=dict(render_fields,mode=enum('gray base atmosphere 灰模 本色 气氛'),view=view,ids=IDS,
        source=enum('scene visible export proposal assembly gia',description='可见原稿、当前画面、导出范围、提案副本、实际拼装、核验后的千星文件'),
        conversion=dict(O,description='assembly 使用的转换设置，字段与 qx_output.convert 相同'),
        proposal=dict(T,description='source=proposal 时必填提案号'),camera=camera,reference=dict(T,description='参考图路径'),
        paired=dict(B,description='source=gia 或 assembly 时同机位并排看原稿导出范围和回读或拼装。assembly 带 proposal 时看试改稿导出范围和试改拼装'),focus=dict(T,description='要测前景遮挡的零件 id'),
        before=dict(T,description='上次 look.images[0] 的单张图路径，自动恢复机位和尺寸，不接受对照拼图'),context=audit),
    align_reference=dict(options=obj(dict(fspy=dict(T,description='已校准的 .fspy 工程或导出的 fSpy JSON，不能混用选点参数'),
        landmarks_3d=array(V,3,maxItems=32),landmarks_2d=array(pair,3,maxItems=32,description='对应模型点的左上角起算像素坐标，非归一化'),
        init_pos=V,init_rot_mat=matrix,init_focal_px=positive,heldout_3d=array(V,1,maxItems=32),heldout_2d=array(pair,1,maxItems=32),
        image_size=array(interval(1,1000000,I),2,maxItems=2,description='原图宽高像素'),max_iters=interval(1,100,I)),
        oneOf=[dict(required=['landmarks_3d','landmarks_2d','image_size','init_pos']),dict(required=['fspy'])],
        description='只填 fspy，或提供选点组 landmarks_3d、landmarks_2d、image_size、init_pos。至少 4 个不共面的点才判可靠。独立验证点 3D/2D 成对提供')),
    render_views=dict(render_fields,source=enum('scene visible export gia'),views=array(view,1,uniqueItems=True),folder=T,selected=B,
        camera=dict(O,additionalProperties=camera,description='视角名到相机记录的映射'),raw_colors=B,
        mode=enum('studio scene softbox daylight sunset night overcast interior day dusk')))
light_params=dict(kind=enum('point spot'),radius=positive,intensity=nonnegative,draw_distance=positive,
    angle=dict(N,exclusiveMinimum=0,maximum=180,description='聚光全锥角，度'),enabled=B)
light_ids=array(T,uniqueItems=True,description='稿内灯光 id 列表，不能重复')
sky_params=dict(hour=interval(0,23,I),stars=B,star_density=nonnegative,star_intensity=nonnegative,
    milky_way=B,milky_intensity=nonnegative,clouds=B,cloud_intensity=nonnegative,follows_clock=B,applies_at_start=B,light_ids=light_ids)
light=dict(light=dict(light_params,id=T,name=T,group=T,position=V,rotation=V,
        color=dict(ID,description='RGB 十六进制 #RRGGBB 或整数'),params=obj(light_params)),
    environment=dict(sky_params,id=T,name=T,group=T,params=obj(sky_params)),
    light_links=dict(id=dict(T,description='天色 id，省略则取活动件'),light_ids=light_ids,
                     mode=enum('add remove set',description='新增、移除或改为列表中的灯，set 配空列表可解除全部关联')),
    light_report={})
frame=dict(seq=dict(I,description='pick_capture 最近截图编号，视角、稿件或原图变化后须重新拍摄'),
           sessionId=dict(T,description='同一截图的 sessionId'))
selection=dict(mode=enum('replace add subtract toggle intersect'),select=dict(B,description='是否改选区。框选、编号和 pick_select 默认改，其余默认只读'))
by=dict(id=T,ids=array(T),by=enum('ids all clear invert group linked touching inside axis name color type asset layer'),
        value=dict(ID,description='按条件填颜色、种类、素材编号或层名，缺省对照活动件'),name=T,
        axis=enum('X Y Z'),entire=B,tolerance=dict(nonnegative,description='RGB 欧氏距离，默认 40'))
picking=dict(
    pick_capture=dict(maxEdge=interval(256,1600,I),path=dict(T,description='可选，另存工作区 PNG')),
    pick_surface=dict(frame,**selection,x=N,y=N,objectId=dict(T,description='截图 objects 的 id，与 x、y 二选一'),
        display_rect=dict(oneOf=[array(N,4,maxItems=4),obj(dict(left=N,top=N,width=positive,height=positive),'left','top','width','height')],
            description='缺省 x、y 以左上角为原点，范围 0 到 1。传入显示框时 x、y 用同单位的图框坐标'),
        depth=dict(index,description='沿射线命中层号，从近到远，从 0 起'),through=B,skip_transparent=B,expand=B,
        plane=obj(dict(origin=V,normal=triple),description='未点中时求辅助平面交点')),
    pick_box=dict(frame,**selection,rect=array(interval(0,1),4,maxItems=4,description='左上、右下的 x,y，按截图归一化'),through=B,skip_transparent=B),
    pick_select=dict(by,**selection),pick_visibility=dict(id=T,ids=array(T),action=enum('hide show show_all isolate lock unlock')),
    pick_scope=dict(selection,id=T,face=index,expand=dict(B,description='扩大到联动件')),
    pick_candidates=dict(frame,**by),pick_number=dict(frame,**selection,number=line))
drawing=enum('floor-plan foundation-plan reflected-ceiling-plan roof-plan site-plan')
dimension=dict(frame,mode=enum('linear radius diameter center-mark chord arc-length angular coordinate'),
    chainMode=enum('point-to-point continuous'),featureCount=interval(1,999,I),showCenterMark=B,prefix=dict(T,maxLength=40),
    suffix=dict(T,maxLength=40),textOverride=dict(type=['string','null'],minLength=1,maxLength=120),
    datumPolicy=enum('centerline wall-face structural-face finish-face'),terminator=enum('architectural-tick filled-arrow open-arrow dot'),
    textPosition=enum('above centered'),imperialPrecision=enum('1 1/2 1/4 1/8 1/16'),metricNotation=enum('meters millimeters'),
    extensionStartGap=interval(0,1),extensionOvershoot=interval(0,1),drawingType=drawing,
    drawingOverrides=array(obj(dict(drawingType=drawing,presentation=enum('shown omit controlled'),
        suppressedSegmentIndexes=array(interval(0,999,I),maxItems=200)),'drawingType','presentation'),maxItems=5),
    controllingDimensionId=dict(type=['string','null']),baseline=dict(type=['object','null'],properties=dict(
        origin=array(N,2,maxItems=3),direction=array(N,2,maxItems=3)),required=['origin','direction']),
    unit=enum('metric imperial'),skip_transparent=B,points=array(point,1,description='截图点，使用截图时提供 seq 与 sessionId'),
    anchors=array(dict(oneOf=[V,dict(O,properties=dict(uid=T,point=V,local=V,face=index,instance=O))]),1,
                  description='世界坐标、含 point 的点选返回值，或 uid 和零件 local 坐标，优先于 points'))
comment=dict(frame,text=dict(T,minLength=1),points=array(point,2),xy=point,id=T,skip_transparent=B)
mark=dict(pick_dimension=dimension,pick_annotate=comment,pick_edit=dict(dimension,note=T,text=T,id=T,xy=point),
    pick_remove=dict(note=T),pick_restore=dict(note=T),pick_notes=dict(note=T,drawing=drawing,original=B),
    fit_space=dict(axis=dict(oneOf=[enum('X Y Z'),triple]),bounds=dict(pair,description='两端位置，与 between 二选一'),
        between=array(T,2,maxItems=2,uniqueItems=True),occupied=array(T),item=dict(T,description='待放物件 id，与 width 二选一'),
        width=positive,margin=nonnegative,gap=nonnegative,count=interval(1,1000000000,I),budget=index,unit=dict(I,minimum=1)))

def extend(extra,required,returns=None):
    for group in (art,light,picking,mark):extra.update(group)
    required['painting']=['path','mode']
    if returns is not None:returns['painting']='painting 含 camera、count、planes、collision_mode，栅格含 raster.settings、计划复用及变化像素。方块返回 block.faces、来源和底面损失。fit.splat 有旧稿指纹、ir_path、project_path、实际 winners。preview_only 生成提案，look 传 camera 同角度复看'
    required.update(align_reference=['options'],pick_surface=['seq'],pick_box=['seq','rect'],pick_visibility=['action'],
        pick_candidates=['seq'],pick_number=['seq','number'],pick_annotate=['seq','points','text'],
        pick_remove=['note'],pick_restore=['note'],pick_edit=['note'])
    if returns is not None:
        returns.update(art_query='问题直接返回首篇 document.content 与 media 原图。document.remaining_lines、remaining_chars 和 next_start 续文，remaining_images 和 next_image_offset 续图。sources 按 offset 翻篇，资料原文/ 为包外原件。cases、results、preferences 是另外列出的本机经验和作者偏好',
            look='images、picture、cameras、included、color_estimates、preferences、audit。对照时有 comparison、原稿与回读的差异位置',
            align_reference='ok、camera、projected、errors_px、final_rms_px 和 heldout_rms_px。ok 为假时需补点或手调',
            notes='读取时含 notes、text、manual、locks、revision，更新时返回变更或提案',
            render_views='folder、images、picture、cameras、mode、source、color_estimates',
            pick_capture='seq、sessionId、objects、camera、png 和可选的 source',
            pick_surface='kind、uid、face、point、normal、depth、layers、canStand、scope。点空时 uid 为空',
            pick_candidates='choices 中每件的 number、uid、xy 和截图内编号位置，另有 png、seq、sessionId',
            pick_box='hits 和可选的最终 selected、active',pick_select='selected、active、count 及操作号',
            pick_number='uid 和编号对应的物件，改选后返回 selected、active',
            pick_scope='uid、scope 和最小可编辑范围。expand 可展开联动',pick_visibility='隐藏或锁定变更及操作号',
            pick_notes='items 中的 valid 标识锚点是否仍有效，失效项附原因',pick_dimension='note 和 segments 中的量尺结果',
            pick_annotate='圈注号 note，原图和机位用 pick_notes 查',pick_edit='更新的 note 和 segments',
            pick_restore='恢复圈注时的机位',pick_remove='移除的 note 和操作号',fit_space='净空范围、实测投影 measured、可行数量及边界条件',
            light_links='天色关联的 light_ids 和变更记录',light_report='灯光与天色关联检查、强度和资源警告')

