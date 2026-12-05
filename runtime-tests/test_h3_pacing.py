"""CPU-only tensors, deterministic controller clocks and pure-CPU worker tests."""
from contextlib import contextmanager
import copy
import importlib.util
import os
from pathlib import Path
import subprocess
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import torch

HERE=Path(__file__).resolve().parent
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
M=load("CPU_ONLY_H3_Pacing_v2",HERE.parent/"custom_nodes/SparkAI_H3Pacing/__init__.py")
E=load("CPU_ONLY_native_WrapperExecutor_v2",Path(os.environ["COMFYUI_ROOT"]) / "comfy/patcher_extension.py")
def row(margin=45.,thermal=False):return {"gpu_index":0,"temperature_c":50.,"tlimit_margin_c":margin,"sw_thermal_active":thermal}
def wait_until(fn,seconds=1.):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        if fn():return
        time.sleep(.005)
    raise AssertionError("CPU fixture timed out waiting for worker")

class FakeRuntime:
    def __init__(self,capture=False,cancel_after=None):
        self.clock=0.;self.capture=capture;self.cancel_after=cancel_after;self.cancels=0;self.syncs=0;self.depth=0;self.slept=0.
    def now(self):return self.clock
    def sleep(self,seconds):assert self.depth>0 and seconds>=0;self.clock+=seconds;self.slept+=seconds
    def cancel(self):
        self.cancels+=1
        if self.cancel_after is not None and self.cancels>=self.cancel_after:raise RuntimeError("CPU_CANCEL")
    def capturing(self):return self.capture
    def synchronize(self):assert self.depth>0;self.syncs+=1;self.clock+=.1
    @contextmanager
    def pause_graph(self):
        self.depth+=1
        try:yield
        finally:self.depth-=1

class FakeObserver:
    def __init__(self,runtime,window=5.,value=None):self.runtime=runtime;self.window=window;self.value=value or (lambda t:row());self.began=None;self.stopped=False;self.latest=[]
    def start(self):self.began=self.runtime.now();return self
    def snapshot(self,at=None):
        at=self.runtime.now() if at is None else at;elapsed=at-self.began
        samples=[{**self.value(t),"at":self.began+t,"seq":t+1} for t in range(int(elapsed)+1)];recent=[r for r in samples if at-r['at']<=self.window]
        self.latest=samples
        return {"latest":recent[-1],"rows":recent,"age_seconds":at-recent[-1]['at'],"observation_span_seconds":samples[-1]['at']-self.began,"worst_margin_c":min(r['tlimit_margin_c'] for r in recent),"any_sw_thermal_active":any(r['sw_thermal_active'] for r in recent),"max_temperature_c":50.}
    def stop(self):self.stopped=True;return True
    def summary(self):return {"observer_exited":self.stopped,"observer_samples":len(self.latest)}

class MiniMaxH3Model(torch.nn.Module):
    def __init__(self,count=3,fail=False):
        super().__init__();self.blocks=torch.nn.ModuleList([torch.nn.Linear(3,3) for _ in range(count)]);self.calls=0;self.fail=fail;self.options=None
        with torch.no_grad():
            for index,block in enumerate(self.blocks):block.weight.copy_(torch.eye(3)*(index+1));block.bias.fill_(.125)
    def forward(self,x,timestep=None,context=None,transformer_options=None):
        options=transformer_options or {};self.options=options
        for index,block in enumerate(self.blocks):
            def original(args):
                self.calls+=1
                if self.fail and self.calls==2:raise RuntimeError("CPU_MODEL_ERROR")
                return {"img":block(args['img'])}
            replacement=options.get('patches_replace',{}).get('dit',{}).get(('double_block',index))
            x=(replacement({'img':x},{'original_block':original}) if replacement else original({'img':x}))['img']
        return x

class FakePatcher:
    def __init__(self):self.wrappers={}
    def clone(self):
        result=FakePatcher();result.wrappers={k:{key:list(items) for key,items in rows.items()} for k,rows in self.wrappers.items()};return result
    def remove_wrappers_with_key(self,kind,key):self.wrappers.get(kind,{}).pop(key,None)
    def add_wrapper_with_key(self,kind,key,value):self.wrappers.setdefault(kind,{})[key]=[value]

class PacingV2Tests(unittest.TestCase):
    def setup_wrapper(self,runtime=None,value=None,**settings):
        runtime=runtime or FakeRuntime();observers=[]
        def factory(rt,interval,window):
            obs=FakeObserver(rt,window,value);observers.append(obs);return obs
        wrapper=M.PacingWrapper(runtime_factory=lambda args:runtime,observer_factory=factory,**settings)
        return runtime,observers,wrapper
    def run_model(self,model,wrapper,options=None,keyword=False,wrappers=None):
        executor=E.WrapperExecutor.new_class_executor(model.forward,model,wrappers or [wrapper]);x=torch.tensor([[.5,1.,1.5]])
        return executor.execute(x,None,None,transformer_options=options or {}) if keyword else executor.execute(x,None,None,options or {})
    def test_exact_tensor_RNG_options_and_no_module_hooks(self):
        model=MiniMaxH3Model();expected=model(torch.tensor([[.5,1.,1.5]]));model.calls=0;options={'keep':'original','patches_replace':{'dit':{},'other':{'preserve':7}}};before=copy.deepcopy(options)
        runtime,observers,wrapper=self.setup_wrapper();rng=torch.random.get_rng_state().clone();actual=self.run_model(model,wrapper,options)
        self.assertTrue(torch.equal(actual,expected));self.assertTrue(torch.equal(rng,torch.random.get_rng_state()));self.assertEqual(options,before);self.assertEqual(model.calls,3)
        self.assertTrue(all(not item._forward_hooks for item in model.modules()));self.assertEqual(model.options['patches_replace']['dit'],{})
        self.assertTrue(observers[0].stopped and wrapper.last_summary['observer_joined']);self.assertEqual(wrapper.last_summary['boundaries'],7)
    def test_existing_replacement_called_once(self):
        model=MiniMaxH3Model();calls=[]
        def old(args,extra):calls.append(1);value=extra['original_block'](args);value['img']=value['img']+2;return value
        options={'patches_replace':{'dit':{('double_block',1):old}}};expected=model(torch.tensor([[.5,1.,1.5]]),transformer_options=options);calls.clear();model.calls=0
        runtime,obs,wrapper=self.setup_wrapper();actual=self.run_model(model,wrapper,options)
        self.assertTrue(torch.equal(actual,expected));self.assertEqual(calls,[1]);self.assertEqual(model.calls,3);self.assertIs(options['patches_replace']['dit'][('double_block',1)],old)
    def test_fixed_rest_each_completed_block_is_synchronized_and_traced(self):
        runtime,obs,wrapper=self.setup_wrapper();self.run_model(MiniMaxH3Model(),wrapper)
        self.assertEqual(wrapper.last_summary['fixed_block_rests'],3);self.assertAlmostEqual(wrapper.last_summary['fixed_block_rest_seconds'],3.)
        self.assertEqual(runtime.syncs,8);self.assertTrue(wrapper.last_summary['final_sync_done']);self.assertEqual(runtime.depth,0)
    def test_initial_observer_collects_full_recent_window_across_step_boundary(self):
        runtime,obs,wrapper=self.setup_wrapper();self.run_model(MiniMaxH3Model(),wrapper)
        self.assertGreaterEqual(wrapper.last_summary['paused_seconds'],5.)
    def test_model_exception_restores_local_options_and_stops_observer(self):
        runtime,obs,wrapper=self.setup_wrapper();model=MiniMaxH3Model(fail=True)
        with self.assertRaisesRegex(RuntimeError,'MODEL_ERROR'):self.run_model(model,wrapper)
        self.assertTrue(obs[0].stopped and wrapper.last_summary['observer_joined']);self.assertEqual(model.options['patches_replace']['dit'],{});self.assertEqual(runtime.depth,0)
    def test_cancellation_is_responsive_and_worker_scope_stops(self):
        runtime=FakeRuntime(cancel_after=5);_,obs,wrapper=self.setup_wrapper(runtime)
        with self.assertRaisesRegex(RuntimeError,'CPU_CANCEL'):self.run_model(MiniMaxH3Model(),wrapper)
        self.assertLessEqual(runtime.slept,.5);self.assertTrue(obs[0].stopped);self.assertEqual(runtime.depth,0)
    def test_capture_skips_all_sync_fixed_rest_and_cooldown_with_warning(self):
        runtime,obs,wrapper=self.setup_wrapper(FakeRuntime(capture=True))
        with self.assertLogs(level='WARNING'):self.run_model(MiniMaxH3Model(),wrapper)
        self.assertEqual(runtime.syncs,0);self.assertEqual(runtime.slept,0);self.assertEqual(wrapper.last_summary['capture_skips'],8);self.assertTrue(obs[0].stopped)
    def test_keyword_options_and_duplicate_boundary_nonrecursion(self):
        runtime=FakeRuntime();_,obs,one=self.setup_wrapper(runtime);_,obs2,two=self.setup_wrapper(runtime)
        model=MiniMaxH3Model();self.run_model(model,one,{'keep':'keyword'},keyword=True,wrappers=[one,two])
        self.assertEqual(model.calls,3);self.assertEqual(two.last_summary['fixed_block_rests'],3);self.assertEqual(one.last_summary['fixed_block_rests'],0)
        self.assertTrue(obs[0].stopped and obs2[0].stopped);self.assertEqual(model.options['keep'],'keyword')
    def test_MODEL_clone_removes_only_owned_v1_v2_keys(self):
        source=FakePatcher();source.add_wrapper_with_key(M.WRAPPER_TYPE,'unrelated',object());source.add_wrapper_with_key(M.WRAPPER_TYPE,M.OLD_KEY,object())
        result=M.SparkAIH3ThermalPacing().pace(source,30,40,1,5,3,1,300)[0]
        self.assertIn(M.OLD_KEY,source.wrappers[M.WRAPPER_TYPE]);self.assertNotIn(M.OLD_KEY,result.wrappers[M.WRAPPER_TYPE]);self.assertEqual(len(result.wrappers[M.WRAPPER_TYPE][M.KEY]),1)
        self.assertIs(source.wrappers[M.WRAPPER_TYPE]['unrelated'][0],result.wrappers[M.WRAPPER_TYPE]['unrelated'][0])
    def test_sleep_deadline_crossing_never_negative(self):
        runtime=FakeRuntime();obs=FakeObserver(runtime);session=M.Session(runtime,obs)
        runtime.cancel=lambda:setattr(runtime,'clock',runtime.clock+1.)
        with runtime.pause_graph():session._sleep(.25)
        self.assertEqual(runtime.slept,0)
    def test_cooldown_timeout_stops_only_invocation_and_joins(self):
        runtime,obs,wrapper=self.setup_wrapper(value=lambda t:row(10.),max_cooldown=1)
        with self.assertRaisesRegex(RuntimeError,'cooldown timed out'):self.run_model(MiniMaxH3Model(),wrapper)
        self.assertTrue(obs[0].stopped);self.assertEqual(runtime.depth,0)
    def test_four_field_parser_exact_SW_status_and_NA_refusal(self):
        self.assertFalse(M.parse_metrics('0,54.00,41,Not Active',0)['sw_thermal_active']);self.assertTrue(M.parse_metrics('0,80,4,Active',0)['sw_thermal_active'])
        for raw in ('1,54,41,Not Active','0,54,[N/A],Not Active','0,54,41,N/A','0,nan,41,Not Active'):
            with self.assertRaises(RuntimeError):M.parse_metrics(raw,0)
    def test_equal_stable_and_recent_window_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'strictly shorter'):M.PacingWrapper(recent_seconds=3.,stable_seconds=3.)
    def test_observe_interval_above_one_second_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'<=1s'):M.PacingWrapper(observe_seconds=2.)
    def test_stable_window_leaves_a_full_sample_interval_of_slack(self):
        with self.assertRaisesRegex(ValueError,'strictly shorter'):M.PacingWrapper(stable_seconds=4.9,recent_seconds=5.,observe_seconds=1.)
    def test_native_query_has_timeout_and_no_hardware_set_commands(self):
        runtime=object.__new__(M.BackendRuntime);runtime.index=0
        with patch.object(M.subprocess,'run',return_value=SimpleNamespace(stdout='0,54,41,Not Active')) as run:
            self.assertFalse(runtime.query()['sw_thermal_active'])
        command=run.call_args.args[0];self.assertIn('clocks_event_reasons.sw_thermal_slowdown',command[3]);self.assertEqual(run.call_args.kwargs['timeout'],1.5);self.assertTrue(all(not value.startswith('--power-limit') for value in command))
    def test_recent_active_margin4_not_hidden_by_latest_idle40(self):
        observer=M.ThermalObserver(lambda:row(),window=5,now=lambda:2.)
        observer.record(row(4.),0.,0.);observer.record(row(40.),1.,1.);observer.record(row(40.),2.,2.)
        snapshot=observer.snapshot(2.);self.assertEqual(snapshot['latest']['tlimit_margin_c'],40.);self.assertEqual(snapshot['worst_margin_c'],4.)
        self.assertFalse(M.stable_cool(snapshot,40,3,2))
    def test_any_recent_SW_active_blocks_resume_even_at_good_margin(self):
        observer=M.ThermalObserver(lambda:row(),window=5)
        for t in range(5):observer.record(row(45.,t==1),t,t)
        snapshot=observer.snapshot(4.);self.assertTrue(snapshot['any_sw_thermal_active']);self.assertFalse(M.stable_cool(snapshot,40,3,2))
    def test_resume_needs_real_distinct_stable_samples_and_no_large_gap(self):
        observer=M.ThermalObserver(lambda:row(),window=5,max_age=10)
        observer.record(row(45.),0,0);self.assertFalse(M.stable_cool(observer.snapshot(0),40,3,2))
        observer.record(row(45.),4,4);self.assertFalse(M.stable_cool(observer.snapshot(4),40,3,2))
    def test_recent_window_recovers_only_after_peak_ages_out(self):
        observer=M.ThermalObserver(lambda:row(),window=5)
        observer.record(row(4.),0,0)
        for t in range(1,6):observer.record(row(45.),t,t)
        self.assertFalse(M.stable_cool(observer.snapshot(5),40,3,2))
        observer.record(row(45.),6,6);self.assertTrue(M.stable_cool(observer.snapshot(6),40,3,2))
    def test_stale_and_empty_recent_data_fail_closed(self):
        observer=M.ThermalObserver(lambda:row(),window=1,max_age=3);observer.record(row(),0,0)
        with self.assertRaisesRegex(RuntimeError,'stale'):observer.snapshot(4)
        with self.assertRaisesRegex(RuntimeError,'No recent'):observer.snapshot(2)
    def test_slow_query_rejected_without_retimestamping_old_value(self):
        observer=M.ThermalObserver(lambda:row(),max_latency=1.5)
        with self.assertRaisesRegex(RuntimeError,'latency'):observer.record(row(),0.,2.)
        self.assertIsNone(observer.snapshot(2.))
    def test_worker_timeout_or_error_is_reported_and_joined(self):
        for error in (subprocess.TimeoutExpired('CPU_mock_nvidia',1.5),OSError('CPU_mock_query_failure')):
            def query(error=error):raise error
            observer=M.ThermalObserver(query,interval=.01).start()
            wait_until(lambda:observer._error is not None)
            with self.assertRaisesRegex(RuntimeError,'observer failed'):observer.snapshot()
            self.assertTrue(observer.stop());self.assertTrue(observer.summary()['observer_exited'])
    def test_background_observes_during_foreground_busy_then_idle(self):
        active=threading.Event();active.set()
        observer=M.ThermalObserver(lambda:row(4. if active.is_set() else 45.),interval=.01,window=.5,max_age=.5).start()
        try:
            wait_until(lambda:observer.summary()['observer_samples']>=2);active.clear()
            wait_until(lambda:observer.snapshot()['latest']['tlimit_margin_c']==45.)
            snapshot=observer.snapshot();self.assertEqual(snapshot['worst_margin_c'],4.);self.assertEqual(snapshot['latest']['tlimit_margin_c'],45.)
        finally:self.assertTrue(observer.stop())
    def test_bounded_join_reports_incomplete_then_exits_after_own_query_released(self):
        entered=threading.Event();release=threading.Event()
        def query():entered.set();release.wait(1.);return row()
        observer=M.ThermalObserver(query,interval=.01,max_latency=2.).start();self.assertTrue(entered.wait(1.))
        try:
            with self.assertRaisesRegex(RuntimeError,'cleanup is incomplete'):observer.stop(timeout=.01)
            self.assertFalse(observer.summary()['observer_exited'])
        finally:release.set();self.assertTrue(observer.stop(timeout=1.));self.assertTrue(observer.summary()['observer_exited'])

if __name__=='__main__':unittest.main(verbosity=2)
