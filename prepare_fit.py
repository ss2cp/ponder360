"""Lens model and gyro preparation for the ONE X v1 bundle. Writes no pictures."""
import subprocess

import numpy as np

from prepare import DUAL_LENS_SIZE, PACKED_LENS_SIZE, require, tool

S = DUAL_LENS_SIZE


def load_cv():
    import cv2 as cv
    cv.setNumThreads(2)
    return cv


def poly(t):
    return t*(.024134+t*(-7.4557e-5+t*(2.0846e-6-1.4576e-8*t)))


ANGLE = np.linspace(0, 103, 10301)
RHO = poly(ANGLE)/poly(100)


def project(v, lens):
    t = np.rad2deg(np.arccos(np.clip(v[..., 2], -1, 1)))
    norm = np.maximum(1e-9, np.linalg.norm(v[..., :2], axis=-1))
    return lens[:2] + v[..., :2]*(lens[2]*lens[3]*poly(t)/poly(100)/norm)[..., None]


def unproject(x, lens):
    xy = x.reshape(-1, 2) - lens[:2]
    rho = np.linalg.norm(xy, axis=1)
    t = np.deg2rad(np.interp(rho/(lens[2]*lens[3]), RHO, ANGLE))
    return np.column_stack((xy*(np.sin(t)/np.maximum(1e-9, rho))[:, None], np.cos(t)))


def metadata_lenses(offset):
    from scipy.spatial.transform import Rotation as R
    require(isinstance(offset, bytes), 'missing legacy V1 lens offset')
    parts = offset.decode('ascii').split('_')
    require(len(parts) == 16 and parts[0] == '2' and parts[-3:] == ['6080', '3040', '2323'],
            'unrecognized legacy optical model/layout; do not substitute another camera profile')
    vendor = np.asarray(parts[1:13], dtype=float).reshape(2, 6)
    require(np.isfinite(vendor).all() and np.allclose(vendor[0, 3:], 0, atol=.05), 'unexpected legacy lens-0 pose')
    lens = np.column_stack((vendor[:, 1]-[80,3120], vendor[:, 2]-80, vendor[:, 0], [1.,1.]))[::-1].copy()
    require(np.all((lens[:, :2] > 1380) & (lens[:, :2] < 1500)) and
            np.all((lens[:, 2] > 1420) & (lens[:, 2] < 1540)), 'legacy lens centers/radii outside validated geometry')
    pitch, yaw, roll = vendor[1, 3:]
    require(abs(pitch)<8 and abs(yaw)<8 and abs(roll-180)<8, 'legacy pose outside expected range')
    # Empirical legacy ONE X convention (vendor angles are not direct camera poses).
    seed = R.from_euler('yxz', [yaw, pitch, roll-180], degrees=True).as_matrix() @ np.diag([-1,1,-1])
    return lens, seed


def lens_pixels(lens, source_size, target_size):
    result = lens.copy()
    scale = target_size / source_size
    result[..., :2] = (result[..., :2] + .5) * scale - .5
    result[..., 2] *= scale
    return result


def decode(a, lens_index, first, count, size):
    path = a.lens00 if a.packed or lens_index == 1 else a.lens10
    filters = f'scale={size}:{size}:flags=area,format=gray'
    if a.packed:
        x = PACKED_LENS_SIZE if lens_index == 0 else 0
        filters = f'crop={PACKED_LENS_SIZE}:{PACKED_LENS_SIZE}:{x}:0,{filters}'
    seek = max(0, (first - .5) / float(a.fps))
    cmd = [tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-noautorotate',
           '-seek_timestamp', '1', '-ss', f'{seek:.12f}', '-i', str(path), '-map', '0:v:0', '-an',
           '-vf', filters, '-filter_threads', '2',
           '-fps_mode', 'passthrough', '-threads', '1', '-frames:v', str(count), '-f', 'rawvideo', '-']
    data = subprocess.run(cmd, capture_output=True, check=True, timeout=75).stdout
    require(len(data) == size*size*count, f'{path.name}: incomplete source frame sample at frame {first}')
    return np.frombuffer(data, dtype=np.uint8).reshape(count, size, size)


def get_indices(first, last, count):
    return np.unique(np.rint(np.linspace(first, last, count)).astype(int))


def seam(a, lens, seed):
    from scipy.spatial.transform import Rotation as R
    from scipy.optimize import least_squares
    cv = load_cv()
    size = PACKED_LENS_SIZE if a.packed else S
    W,H = 4096,128
    x,y = np.meshgrid(np.arange(W), np.arange(H))
    az, th = x/W*(2*np.pi), np.deg2rad(84+y/H*12)
    rays = np.stack((np.cos(az)*np.sin(th),np.sin(az)*np.sin(th),np.cos(th)), axis=-1)
    mapping = [project(rays,lens[0]), project(rays@seed.T,lens[1])]
    maps = [m.astype('float32') for m in mapping]
    masks = [(np.min(np.minimum(m,size-1-m),axis=-1)>=3).astype('uint8')*255 for m in mapping]
    sift = cv.SIFT_create(nfeatures=2100, contrastThreshold=.014)
    bf = cv.BFMatcher()
    arrays = []
    for i in get_indices(0, a.frames-1, 9):
        descriptions = []
        for j in range(2):
            gray=decode(a,j,int(i),1,size)[0]
            strip=cv.remap(gray,maps[j],None,cv.INTER_LINEAR)
            key,des=sift.detectAndCompute(strip,masks[j]); descriptions.append((np.asarray([k.pt for k in key]),des))
        (u,ud),(v,vd)=descriptions
        if ud is None or vd is None or min(len(ud), len(vd)) < 4:
            continue
        back = {m.queryIdx:m.trainIdx for m in bf.match(vd,ud)}
        hit=[]
        for candidates in bf.knnMatch(ud,vd,k=2):
            if len(candidates)<2: continue
            m,n=candidates
            if m.distance < .77*n.distance and back.get(m.trainIdx)==m.queryIdx:
                q,k=u[m.queryIdx],v[m.trainIdx]
                if abs(q[0]-k[0])<110:
                    hit.append((q,k))
        if len(hit)>=8:
            arrays.append(np.asarray(hit))
    if len(arrays)<4:
        return None, dict(seam_fit_reason='need reliable overlap matches in four sampled frames', seam_matched_times=len(arrays))
    arr=np.concatenate(arrays)
    angles=arr[:,:,0]/W*(2*np.pi); theta=np.deg2rad(84+arr[:,:,1]/H*12)
    d=np.stack((np.cos(angles)*np.sin(theta),np.sin(angles)*np.sin(theta),np.cos(theta)),axis=-1)
    raw00=project(d[:,1]@seed.T,lens[1]); d10=d[:,0]
    raw10 = project(d10, lens[0]) if a.packed else None
    labels=np.repeat(np.arange(len(arrays)),[len(v) for v in arrays]); sectors=np.floor(arr[:,0,0]/W*8).astype(int)
    train=labels%3!=1
    test=~train
    if train.sum()<35 or test.sum()<16 or len(set(sectors[train]))<4:
        return None, dict(seam_fit_reason='too little independent temporal or angular overlap coverage', seam_matches=len(arr))

    def mismatch(p):
        l=lens[1].copy(); l[3]*=1+p[3]
        M=seed@R.from_rotvec(p[:3]).as_matrix()
        direction = d10
        if a.packed:
            other_lens = lens[0].copy()
            other_lens[3] *= 1 + p[4]
            direction = unproject(raw10, other_lens)
        return direction @ M.T - unproject(raw00, l)

    limits = np.array([.12, .12, .12] + [.035] * (2 if a.packed else 1))
    weight = np.sqrt(np.minimum(1, 45 / np.bincount(labels)[labels]))
    initial = np.zeros(len(limits))
    fit=least_squares(lambda p:(mismatch(p)[train]*weight[train,None]).ravel(),initial,bounds=(-limits,limits),loss='soft_l1',f_scale=.003)
    errs=[np.rad2deg(np.linalg.norm(mismatch(p),axis=1)) for p in (initial,fit.x)]
    init, med = [float(np.median(e[test])) for e in errs]
    p80=float(np.quantile(errs[1][test],.8))
    info=dict(seam_matches=len(arr),seam_matched_times=len(arrays),seam_holdout_initial_deg=init,seam_holdout_fit_deg=med,seam_holdout_p80_deg=p80)
    if not fit.success or np.any(abs(fit.x)>.96*limits) or med>max(.18,.95*init) or med>.5 or p80>1.3 or len(set(sectors[errs[1]<.45]))<4:
        return None, dict(info,seam_fit_reason='overlap fit failed independent angular error/coverage checks')
    result=lens.copy(); result[1,3]*=1+fit.x[3]
    if a.packed:
        result[0,3] *= 1 + fit.x[4]
    return (result,seed@R.from_rotvec(fit.x[:3]).as_matrix()),info


def track_motion(a, lens):
    from scipy.spatial.transform import Rotation as R
    cv = load_cv()
    fps=float(a.fps); size=360
    lens = lens_pixels(lens, S, size)
    mask=np.zeros((size,size),np.uint8); cv.circle(mask,tuple(np.rint(lens[:2]).astype(int)),143,255,-1)
    rates,times,blocks=[],[],[]
    # Up to 8 one-second read-only bursts spread across the clip.
    window=min(a.frames,31)
    starts=get_indices(0,a.frames-window,min(8,max(1,a.frames//window)))
    for j,start in enumerate(starts):
        im=decode(a,0,int(start),window,size)
        for i in range(0,window-2,2):
            aa,bb=im[i],im[i+2]
            p=cv.goodFeaturesToTrack(aa,180,.01,7,mask=mask)
            if p is None or len(p)<24: continue
            q,s,_=cv.calcOpticalFlowPyrLK(aa,bb,p,None)
            back,b,_=cv.calcOpticalFlowPyrLK(bb,aa,q,None)
            valid=(s.ravel()>0)&(b.ravel()>0)&(np.linalg.norm((p-back).reshape(-1,2),axis=1)<.75)
            if valid.sum()<24: continue
            x,y=unproject(p[valid],lens),unproject(q[valid],lens)
            rot=R.align_vectors(x,y)[0]
            for _ in range(3):
                e=np.linalg.norm(rot.apply(y)-x,axis=1)
                ok=e<np.quantile(e,.65)+.002
                rot=R.align_vectors(x[ok],y[ok])[0]
            if np.median(np.linalg.norm(rot.apply(y)-x,axis=1))>.014: continue
            rates.append(rot.as_rotvec()*fps/2); times.append((start+i+1)/fps); blocks.append(j)
    return np.asarray(times), np.asarray(rates).reshape(-1,3), np.asarray(blocks)


def visual_gyro(a,lens,ts,rate,bias,base,off0):
    from scipy.spatial.transform import Rotation as R
    from scipy.optimize import least_squares
    from scipy.ndimage import gaussian_filter1d
    t,v,blocks=track_motion(a,lens)
    useful=(np.linalg.norm(v,axis=1)>.20)&(t>ts[0]+.09)&(t<ts[-1]-.09)
    t,v,blocks=t[useful],v[useful],blocks[useful]
    train=blocks%3!=1; test=~train
    sm=gaussian_filter1d(rate-bias,.018/np.median(np.diff(ts)),axis=0)
    if train.sum()<22 or test.sum()<10 or len(set(blocks))<3 or np.linalg.svd(v[train],compute_uv=False)[1]<.35:
        info=dict(gyro_fit_reason='insufficient independent visual rotation',gyro_motion_samples=len(t))
        if len(t)>=10 and len(set(blocks))>=2:
            g=np.column_stack([np.interp(t+off0,ts,c) for c in sm.T])@base.T
            info['gyro_sparse_baseline_rel']=float(np.median(np.linalg.norm(g-v,axis=1)/np.linalg.norm(v,axis=1)))
        return None,info

    def predict(p):
        g=np.column_stack([np.interp(t+p[3],ts,c) for c in sm.T]); M=R.from_rotvec(p[:3]).as_matrix()@base
        return g@M.T

    limits=[.26,.26,.26,.080]
    initial=[0,0,0,off0]
    fit=least_squares(lambda p:(predict(p)[train]-v[train]).ravel(), initial,bounds=(-np.array(limits),limits),loss='soft_l1',f_scale=.09)
    i=np.linalg.norm(predict(initial)[test]-v[test],axis=1)
    e=np.linalg.norm(predict(fit.x)[test]-v[test],axis=1)
    velocity=np.linalg.norm(v[test],axis=1)
    err=float(np.median(e)); init=float(np.median(i)); relative=float(np.median(e/velocity)); baseline_relative=float(np.median(i/velocity))
    info=dict(gyro_motion_samples=len(t),gyro_holdout_initial_rad_s=init,gyro_holdout_baseline_rel=baseline_relative,gyro_holdout_fit_rad_s=err,gyro_holdout_rel=relative)
    if not fit.success or np.any(np.abs(fit.x)>.97*np.asarray(limits)) or relative>.36 or err>max(.07,.95*init):
        return None,dict(info,gyro_fit_reason='visual fit did not improve independent motion agreement')
    return (R.from_rotvec(fit.x[:3]).as_matrix()@base,float(fit.x[3])),info


def unpack_imu(raw, report, frames, fps):
    data=np.frombuffer(raw,dtype=[('stamp','<u8'),('acc','<f8',3),('rate','<f8',3)])
    # This firmware stores milliseconds in both protobuf and record timestamps,
    # unlike newer raw streams. Strict bounds and coverage detect wrong units.
    ts=(data['stamp'].astype(float)-report['first_frame_timestamp_ms']-report['gyro_timestamp_offset_ms'])/1000
    d=np.diff(ts); end=(frames-1)/float(fps)
    require(len(ts)>100 and ts[0]<=0 and ts[-1]>=end and np.all(d>0) and .0008<=np.median(d)<=.012 and d.max()<.085,
            'IMU timestamps do not monotonically cover the video, or have unsupported units/gaps')
    acc,rate=data['acc'],data['rate']
    require(np.isfinite(acc).all() and np.isfinite(rate).all() and np.max(abs(rate))<100 and np.max(abs(acc))<32,
            'gyro or accelerometer samples out of supported range')
    return ts,acc,rate


def gravity(a,ts,acc,rate,bias,ac_bias,M,off,report):
    from scipy.spatial.transform import Rotation as R
    from scipy.ndimage import gaussian_filter1d
    corrected=acc+ac_bias
    magnitude=np.linalg.norm(corrected,axis=1)
    q=np.quantile(magnitude,[.1,.5,.9]); report['accel_norm_p10_p50_p90_g']=q.tolist()
    good=(magnitude>=.65)&(magnitude<=1.35)
    require(.75<=q[1]<=1.25 and good.mean()>.58,'accelerometer lacks a reliable gravity reference (motion or calibration)')
    step=(.5*(rate[1:]+rate[:-1])-bias)*np.diff(ts)[:,None]
    delta=R.from_rotvec(step).as_quat()
    # Accumulate scalar-last unit quaternions in the raw IMU frame.
    quat=np.empty((len(ts),4)); quat[0]=[0,0,0,1]
    x=y=z=0.; w=1.
    for i,(a0,b0,c0,d0) in enumerate(delta,1):
        x,y,z,w=(w*a0+x*d0+y*c0-z*b0, w*b0-x*c0+y*d0+z*a0,
                 w*c0+x*b0-y*a0+z*d0, w*d0-x*a0-y*b0-z*c0)
        quat[i]=(x,y,z,w)
    rot=R.from_quat(quat)
    # Smooth about 0.75 s in the integrated frame, discounting strong motion.
    world=rot.apply(corrected)
    weight=np.exp(-((magnitude-1)/.20)**2)*good
    sigma=.75/np.median(np.diff(ts))
    smooth=gaussian_filter1d(world*weight[:,None],sigma,axis=0,mode='nearest')
    support=gaussian_filter1d(weight,sigma,mode='nearest')
    coherence=np.linalg.norm(smooth,axis=1)/np.maximum(support,1e-8)
    report['gravity_local_support_min']=float(support.min()); report['gravity_coherence_p05']=float(np.quantile(coherence,.05))
    require(float(support.min())>.025 and float(np.quantile(coherence,.05))>.65,'insufficient local gravity evidence during sustained motion')
    down=-rot.inv().apply(smooth)@M.T
    tf=np.arange(a.frames)/float(a.fps)+off
    require(tf[0]>=ts[0]-.010 and tf[-1]<=ts[-1]+.010,'aligned gyro would require extrapolation')
    xyz=np.column_stack([np.interp(tf,ts,c) for c in down.T])
    return xyz/np.linalg.norm(xyz,axis=1)[:,None]


def fit_optics(a):
    lens, seed = metadata_lenses(a.offset)
    size = PACKED_LENS_SIZE if a.packed else S
    fitted, info = seam(a, lens_pixels(lens, S, size), seed)
    if fitted is None:
        reason = info.get('seam_fit_reason', 'overlap fit refused')
        raise ValueError(f'{reason}. Choose a better seam reference or use a matching capture-mode profile.')
    a.report.update(info)
    lens, partner = fitted
    return lens_pixels(lens, size, S), partner


def motion_data(a):
    ts, acc, rate = unpack_imu(a.raw, a.report, a.frames, a.fps)
    corrected = acc + a.ac_bias
    stationary = (np.linalg.norm(rate, axis=1) < .12) & (abs(np.linalg.norm(corrected, axis=1) - 1) < .12)
    bias = np.median(rate[stationary], axis=0) if stationary.sum() > .20/np.median(np.diff(ts)) else np.zeros(3)
    a.report['gyro_bias_rad_s'] = bias.tolist()
    return ts, acc, rate, bias


def fit_gyro(a, lens, ts, rate, bias, profile=None):
    base = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0.]])
    off0 = 0.
    if profile:
        base = np.asarray(profile['gyro_to_lens10'], dtype=float)
        off0 = float(profile['gyro_offset_seconds'])
        require(rotation_matrix(base) and abs(off0) < .08, 'invalid local profile gyro calibration')
    fitted, info = visual_gyro(a, lens, ts, rate, bias, base, off0)
    a.report.update(info)
    if fitted is not None:
        a.report['gyro'] = 'per-take optical motion alignment'
        return fitted
    if profile:
        disagreement = info.get('gyro_holdout_baseline_rel', info.get('gyro_sparse_baseline_rel', 0))
        require(disagreement < .65, 'local profile gyro alignment disagrees with this recording')
        a.report['gyro'] = 'matched local camera profile (review the horizon)'
        return base, off0
    raise ValueError(info.get('gyro_fit_reason', 'visual gyro fit refused'))


def derive_profile(reference, motion):
    lens, partner = fit_optics(reference)
    ts, _, rate, bias = motion_data(motion)
    motion_lens = lens[0]
    if reference.packed != motion.packed:
        motion_lenses, _ = metadata_lenses(motion.offset)
        motion_lens = motion_lenses[0]
    axes, offset = fit_gyro(motion, motion_lens, ts, rate, bias)
    validate_optics(lens, partner)
    require(rotation_matrix(axes), 'invalid fitted gyro calibration')
    return dict(version=2 if reference.packed else 1, rig=reference.rig, lens=lens.tolist(), partner=partner.tolist(),
                gyro_to_lens10=axes.tolist(), gyro_offset_seconds=offset)


def rotation_matrix(matrix):
    return (matrix.shape == (3, 3) and np.isfinite(matrix).all()
            and np.allclose(matrix @ matrix.T, np.eye(3), atol=1e-6)
            and np.linalg.det(matrix) > .999999)


def make(a, dest, profile):
    if profile and (profile['version'] == 2) == a.packed:
        lens = np.asarray(profile['lens'], dtype=float)
        partner = np.asarray(profile['partner'], dtype=float)
        validate_optics(lens, partner)
        a.report['seam'] = 'matched local camera profile'
    else:
        lens, partner = fit_optics(a)
        a.report['seam'] = 'lens metadata plus overlap fit'
    ts, acc, rate, bias = motion_data(a)
    axes, offset = fit_gyro(a, lens[0], ts, rate, bias, profile)
    a.report['gyro_visual_offset_ms'] = 1000 * offset
    a.report['gyro_to_lens10'] = axes.tolist()
    xyz = gravity(a, ts, acc, rate, bias, a.ac_bias, axes, offset, a.report)
    np.savetxt(dest/'down.csv', xyz, delimiter=',', header='downX,downY,downZ', comments='', fmt='%.8f')
    np.savetxt(dest/'partner.txt', partner, fmt='%.16g')
    size = PACKED_LENS_SIZE if a.packed else S
    np.savetxt(dest/'lens.txt', lens_pixels(lens, S, size), fmt='%.9g')


def validate_optics(lens, partner):
    require(rotation_matrix(partner) and partner[2, 2] < -.9, 'invalid partner rotation')
    require(lens.shape == (2, 4) and np.isfinite(lens).all()
            and np.all((lens[:, :2] > 1380) & (lens[:, :2] < 1500))
            and np.all((lens[:, 2] > 1420) & (lens[:, 2] < 1540))
            and np.all(abs(lens[:, 3] - 1) < .04), 'invalid lens parameters')


def validate(dest, frames, packed=False):
    with (dest/'down.csv').open() as f:
        require(f.readline().strip()=='downX,downY,downZ', 'invalid gravity header')
        down=np.loadtxt(f,delimiter=',',ndmin=2)
    partner=np.loadtxt(dest/'partner.txt'); lens=np.loadtxt(dest/'lens.txt')
    require(down.shape==(frames,3) and np.isfinite(down).all() and np.max(abs(np.linalg.norm(down,axis=1)-1))<1e-6,
            'invalid gravity vector sequence')
    require(lens.shape == (2, 4), 'invalid lens parameter count')
    size = PACKED_LENS_SIZE if packed else S
    validate_optics(lens_pixels(lens, size, S), partner)
