"""Scoped native-H3 software pacing with asynchronous thermal observation.

No weight/math/precision/hardware changes. Imports are standard library only;
Torch/Comfy are used lazily inside an initialized backend invocation.
"""
from collections import deque
import logging
import math
import os
import subprocess
import threading
import time

KEY="SparkAI.H3.BlockThermalPacing.v2"
OLD_KEY="SparkAI.H3.BlockThermalPacing.v1"
WRAPPER_TYPE="diffusion_model"
LOG="[SparkAI H3 Pacing v2]"


def parse_metrics(csv,index):
    rows=[row.strip().split(",") for row in csv.splitlines() if row.strip()]
    if len(rows)!=1 or len(rows[0])!=4: raise RuntimeError("Unexpected selected-GPU thermal telemetry format")
    gpu,temp,margin,thermal=(part.strip() for part in rows[0])
    try:gpu=int(gpu);temp=float(temp);margin=float(margin)
    except ValueError as error:raise RuntimeError("Selected GPU temperature/T.Limit is not numeric") from error
    if gpu!=index or not(math.isfinite(temp) and math.isfinite(margin)) or not(0<=temp<=120 and -40<=margin<=140):
        raise RuntimeError("Invalid selected-GPU temperature/T.Limit telemetry")
    if thermal not in {"Active","Not Active"}:raise RuntimeError("Selected GPU SW thermal slowdown status unavailable")
    return {"gpu_index":gpu,"temperature_c":temp,"tlimit_margin_c":margin,"sw_thermal_active":thermal=="Active"}


class BackendRuntime:
    def __init__(self,args):
        import torch
        import comfy.model_management as management
        import comfy.model_prefetch as prefetch
        def devices(value):
            if torch.is_tensor(value):
                if value.device.type=="cuda":yield value.device
            elif isinstance(value,(tuple,list)):
                for item in value:yield from devices(item)
            elif isinstance(value,dict):
                for item in value.values():yield from devices(item)
        self.device=next(devices(args),None)
        if self.device is None:raise RuntimeError("H3 pacing requires a CUDA input in the running backend")
        self.index=int(self.device.index if self.device.index is not None else torch.cuda.current_device())
        self.torch=torch;self.management=management;self.prefetch=prefetch
    def now(self):return time.monotonic()
    def sleep(self,seconds):time.sleep(seconds)
    def cancel(self):self.management.throw_exception_if_processing_interrupted()
    def capturing(self):
        with self.torch.cuda.device(self.device):return self.torch.cuda.is_current_stream_capturing()
    def synchronize(self):self.torch.cuda.synchronize(self.device)
    def pause_graph(self):return self.prefetch.pause_malloc_graph(sync=True)
    def query(self):
        command=["nvidia-smi","-i",str(self.index),"--query-gpu=index,temperature.gpu,temperature.gpu.tlimit,clocks_event_reasons.sw_thermal_slowdown","--format=csv,noheader,nounits"]
        result=subprocess.run(command,check=True,capture_output=True,text=True,timeout=1.5,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0)
        return parse_metrics(result.stdout,self.index)


class ThermalObserver:
    """Pure-CPU worker: no Torch, CUDA sync, model access or global cancellation."""
    def __init__(self,query,interval=1.,window=5.,max_age=3.,max_latency=1.5,now=None):
        self.query=query;self.interval=interval;self.window=window;self.max_age=max_age;self.max_latency=max_latency
        self.now=now or time.monotonic;self._stop=threading.Event();self._lock=threading.Lock()
        self._rows=deque(maxlen=512);self._error=None;self._thread=None;self._sequence=0;self._first_at=None
        self.min_margin=None;self.max_temperature=None;self.any_sw_thermal=False;self.max_query_latency=0.
    def record(self,row,started,finished):
        latency=finished-started
        if latency<0 or latency>self.max_latency:raise RuntimeError("Thermal observer query latency exceeded freshness budget")
        with self._lock:
            self._sequence+=1
            if self._first_at is None:self._first_at=finished
            sample={**row,"seq":self._sequence,"started_at":started,"at":finished,"query_latency_seconds":latency}
            self._rows.append(sample)
            margin=row["tlimit_margin_c"];temperature=row["temperature_c"]
            self.min_margin=margin if self.min_margin is None else min(self.min_margin,margin)
            self.max_temperature=temperature if self.max_temperature is None else max(self.max_temperature,temperature)
            self.any_sw_thermal=self.any_sw_thermal or row["sw_thermal_active"]
            self.max_query_latency=max(self.max_query_latency,latency)
        logging.info("%s Observer sample: seq=%d mono=%.6f latency=%.3fs GPU%d temp=%.2fC margin=%.2fC sw_thermal=%s.",LOG,sample["seq"],finished,latency,row["gpu_index"],temperature,margin,row["sw_thermal_active"])
    def _run(self):
        while not self._stop.is_set():
            started=self.now()
            try:self.record(self.query(),started,self.now())
            except Exception as error:
                with self._lock:self._error=error
                self._stop.set();return
            self._stop.wait(max(0.,self.interval-(self.now()-started)))
    def start(self):
        if self._thread is not None:raise RuntimeError("Thermal observer cannot be started twice")
        self._thread=threading.Thread(target=self._run,name="SparkAI-H3-ThermalObserver-v2",daemon=True)
        self._thread.start();return self
    def snapshot(self,at=None):
        at=self.now() if at is None else at
        with self._lock:
            if self._error is not None:raise RuntimeError("Thermal observer failed: "+str(self._error)) from self._error
            rows=list(self._rows);first_at=self._first_at
        if not rows:return None
        age=at-rows[-1]["at"]
        if age<-.01 or age>self.max_age:raise RuntimeError("Thermal observer data is stale; refusing further GPU work")
        recent=[row for row in rows if at-row["at"]<=self.window]
        if not recent:raise RuntimeError("No recent thermal observer data")
        return {"latest":recent[-1],"rows":recent,"age_seconds":age,"observation_span_seconds":rows[-1]["at"]-first_at,"worst_margin_c":min(row["tlimit_margin_c"] for row in recent),"max_temperature_c":max(row["temperature_c"] for row in recent),"any_sw_thermal_active":any(row["sw_thermal_active"] for row in recent)}
    def stop(self,timeout=3.5):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():raise RuntimeError("Thermal observer did not exit within bounded join; cleanup is incomplete")
        return True
    def summary(self):
        with self._lock:
            return {"observer_samples":self._sequence,"observed_min_margin_c":self.min_margin,"observed_max_temperature_c":self.max_temperature,"observed_any_sw_thermal":self.any_sw_thermal,"max_query_latency_seconds":self.max_query_latency,"observer_exited":self._thread is None or not self._thread.is_alive()}


def stable_cool(snapshot,resume_margin,stable_seconds,max_gap):
    if snapshot is None or snapshot["any_sw_thermal_active"] or snapshot["worst_margin_c"]<resume_margin:return False
    rows=snapshot["rows"]
    if rows[-1]["at"]-rows[0]["at"]<stable_seconds:return False
    return all(b["at"]-a["at"]<=max_gap for a,b in zip(rows,rows[1:]))


class Session:
    def __init__(self,runtime,observer,pause_margin=30.,resume_margin=40.,stable_seconds=3.,rest_seconds=1.,max_cooldown=300.):
        self.runtime=runtime;self.observer=observer;self.pause_margin=pause_margin;self.resume_margin=resume_margin
        self.stable_seconds=stable_seconds;self.rest_seconds=rest_seconds;self.max_cooldown=max_cooldown
        self.boundaries=0;self.pauses=0;self.paused_seconds=0.;self.capture_skips=0;self.block_rests=0;self.fixed_rest_seconds=0.
    def _sleep(self,seconds):
        until=self.runtime.now()+seconds
        while self.runtime.now()<until:
            self.runtime.cancel();remaining=until-self.runtime.now()
            if remaining<=0:break
            self.runtime.sleep(min(.25,remaining))
    def _snapshot(self):
        started=self.runtime.now()
        while True:
            self.runtime.cancel();snapshot=self.observer.snapshot(self.runtime.now())
            if snapshot is not None:return snapshot
            if self.runtime.now()-started>=3.:raise RuntimeError("Thermal observer produced no timely first sample")
            self._sleep(.25)
    def _cool_ready(self,snapshot):
        # A fresh observer must cover one full recent window before every new
        # diffusion invocation, so step boundaries cannot discard a prior peak.
        return snapshot["observation_span_seconds"]>=self.observer.window and stable_cool(snapshot,self.resume_margin,self.stable_seconds,2.)
    def boundary(self,label,initial=False,rest=False):
        self.runtime.cancel();self.boundaries+=1
        if self.runtime.capturing():
            self.capture_skips+=1
            if self.capture_skips==1:logging.warning("%s CUDA stream capture detected: sync/rest/cooldown skipped; thermal pacing is NOT guaranteed. Outer guard remains required.",LOG)
            return
        with self.runtime.pause_graph():
            self.runtime.synchronize()
            if rest:
                started=self.runtime.now();self._sleep(self.rest_seconds)
                self.block_rests+=1;self.fixed_rest_seconds+=self.runtime.now()-started
            snapshot=self._snapshot()
            hot=snapshot["worst_margin_c"]<=self.pause_margin or snapshot["any_sw_thermal_active"]
            if not hot and not(initial and not self._cool_ready(snapshot)):return
            self.pauses+=1;started=self.runtime.now();last_log=started
            logging.info("%s Cooling at %s: recent_worst_margin=%.2fC recent_sw_thermal=%s; need all recent margin>=%.2fC and stable %.2fs.",LOG,label,snapshot["worst_margin_c"],snapshot["any_sw_thermal_active"],self.resume_margin,self.stable_seconds)
            while not self._cool_ready(snapshot):
                self.runtime.cancel()
                if self.runtime.now()-started>=self.max_cooldown:raise RuntimeError("H3 pacing cooldown timed out; only this invocation stops")
                self._sleep(min(.25,self.max_cooldown-(self.runtime.now()-started)))
                snapshot=self._snapshot()
                if self.runtime.now()-last_log>=10.:
                    logging.info("%s Still cooling %s: recent_worst=%.2fC sw_thermal=%s age=%.2fs waited=%.2fs.",LOG,label,snapshot["worst_margin_c"],snapshot["any_sw_thermal_active"],snapshot["age_seconds"],self.runtime.now()-started);last_log=self.runtime.now()
            elapsed=self.runtime.now()-started;self.paused_seconds+=elapsed
            logging.info("%s Resuming %s after %.3fs: recent_worst_margin=%.2fC stable_span=%.2fs.",LOG,label,elapsed,snapshot["worst_margin_c"],snapshot["rows"][-1]["at"]-snapshot["rows"][0]["at"])


class BlockBoundary:
    def __init__(self,session,index,previous):
        while isinstance(previous,BlockBoundary):previous=previous.previous
        self.session=session;self.index=index;self.previous=previous
    def __call__(self,args,extra_options):
        self.session.boundary("block."+str(self.index)+".before")
        result=extra_options["original_block"](args) if self.previous is None else self.previous(args,extra_options)
        self.session.boundary("block."+str(self.index)+".after",rest=True)
        return result


class PacingWrapper:
    def __init__(self,pause_margin=30.,resume_margin=40.,observe_seconds=1.,recent_seconds=5.,stable_seconds=3.,rest_seconds=1.,max_cooldown=300.,runtime_factory=None,observer_factory=None):
        if not(7<pause_margin<resume_margin<=70 and .25<=observe_seconds<=1 and 3<=recent_seconds<=10 and 2<=stable_seconds and stable_seconds+observe_seconds<recent_seconds and .25<=rest_seconds<=5 and 1<=max_cooldown<=1800):raise ValueError("Invalid H3 v2 settings: observe interval must be <=1s and stable plus observe duration strictly shorter than recent window")
        self.settings=(float(pause_margin),float(resume_margin),float(observe_seconds),float(recent_seconds),float(stable_seconds),float(rest_seconds),float(max_cooldown))
        self.runtime_factory=runtime_factory or BackendRuntime
        self.observer_factory=observer_factory or (lambda runtime,interval,window:ThermalObserver(runtime.query,interval=interval,window=window,now=runtime.now))
        self.last_summary=None
    def __call__(self,executor,*args,**kwargs):
        module=executor.class_obj
        if module.__class__.__name__!="MiniMaxH3Model" or not(1<=len(getattr(module,"blocks",()))<=100):raise RuntimeError("H3 pacing accepts only native MiniMaxH3Model")
        runtime=self.runtime_factory((args,kwargs));pause,resume,interval,window,stable,rest,maximum=self.settings
        observer=self.observer_factory(runtime,interval,window);session=Session(runtime,observer,pause,resume,stable,rest,maximum)
        values=list(args);keywords=dict(kwargs);supplied=values[3] if len(values)>=4 else keywords.get("transformer_options",{})
        if not isinstance(supplied,dict):raise TypeError("H3 transformer_options must be a dictionary")
        local=dict(supplied);patches=dict(supplied.get("patches_replace",{}));dit=dict(patches.get("dit",{}));original=dict(dit)
        patches["dit"]=dit;local["patches_replace"]=patches
        if len(values)>=4:values[3]=local
        else:keywords["transformer_options"]=local
        started=False;exited=False;final_sync=False
        try:
            observer.start();started=True
            for index in range(len(module.blocks)):
                key=("double_block",index);dit[key]=BlockBoundary(session,index,dit.get(key))
            logging.info("%s Attached %d invocation-local native H3 block replacements; async observer %.2fs, recent window %.2fs, fixed block rest %.2fs.",LOG,len(module.blocks),interval,window,rest)
            session.boundary("first-forward",initial=True)
            result=executor(*values,**keywords)
            if not runtime.capturing():
                with runtime.pause_graph():runtime.synchronize();final_sync=True
            else:
                session.capture_skips+=1;logging.warning("%s Final GPU synchronization skipped during CUDA capture; pacing NOT guaranteed.",LOG)
            return result
        finally:
            dit.clear();dit.update(original)
            try:
                if started:exited=observer.stop()
            finally:
                self.last_summary={"boundaries":session.boundaries,"pauses":session.pauses,"paused_seconds":session.paused_seconds,"capture_skips":session.capture_skips,"fixed_block_rests":session.block_rests,"fixed_block_rest_seconds":session.fixed_rest_seconds,"final_sync_done":final_sync,"local_replacements_restored":True,"shared_module_hooks_added":0,"observer_joined":exited,**observer.summary()}
                logging.info("%s Invocation cleanup: %s",LOG,self.last_summary)


class SparkAIH3ThermalPacing:
    @classmethod
    def INPUT_TYPES(cls):
        number=lambda default,minimum,maximum,step:("FLOAT",{"default":default,"min":minimum,"max":maximum,"step":step})
        return {"required":{"model":("MODEL",),"pause_margin_c":number(30.,8.,50.,1.),"resume_margin_c":number(40.,9.,70.,1.),"observe_seconds":number(1.,.25,1.,.25),"recent_seconds":number(5.,3.,10.,1.),"stable_seconds":number(3.,2.,9.,1.),"rest_seconds":number(1.,.25,5.,.25),"max_cooldown_seconds":number(300.,1.,1800.,1.)}}
    RETURN_TYPES=("MODEL",);FUNCTION="pace";CATEGORY="SparkAI/video"
    DESCRIPTION="Software-only H3 pacing: continuous recent-worst thermal observer plus fixed block rest; preserve quality and outer guard."
    def pace(self,model,pause_margin_c,resume_margin_c,observe_seconds,recent_seconds,stable_seconds,rest_seconds,max_cooldown_seconds):
        wrapper=PacingWrapper(pause_margin_c,resume_margin_c,observe_seconds,recent_seconds,stable_seconds,rest_seconds,max_cooldown_seconds)
        cloned=model.clone()
        for key in (OLD_KEY,KEY):cloned.remove_wrappers_with_key(WRAPPER_TYPE,key)
        cloned.add_wrapper_with_key(WRAPPER_TYPE,KEY,wrapper);return (cloned,)


NODE_CLASS_MAPPINGS={"SparkAIH3ThermalPacing":SparkAIH3ThermalPacing}
NODE_DISPLAY_NAME_MAPPINGS={"SparkAIH3ThermalPacing":"H3 连续观测温控节奏 v2（软件暂停）"}
