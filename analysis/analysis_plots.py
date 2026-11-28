"""Shared-time-axis closed-loop plots and cross-run strategy comparison."""
from pathlib import Path
import matplotlib.pyplot as plt
import pandas as pd

def closed_loop_plot(directory,save_to=None):
    directory=Path(directory)
    readings=pd.read_csv(directory/'readings.csv')
    readings['ReadTimestamp']=pd.to_datetime(readings['ReadTimestamp'],format='mixed',utc=True)
    readings.loc[readings['Quality']!='ok','Value']=float('nan')
    actions=pd.read_csv(directory/'actions.csv')
    actions=actions[actions['effective_timestamp'].notna() & actions['communication_success'].astype(str).str.lower().eq('true')].copy()
    actions['time']=pd.to_datetime(actions['effective_timestamp'],format='mixed',utc=True)
    actions=actions.sort_values('time')
    fig,axes=plt.subplots(8,1,sharex=True,figsize=(14,19),layout='constrained')
    fans={'Low':1,'Medium':2,'High':3,'Auto':4}
    policy_labels=list(dict.fromkeys(actions['control_policy'].dropna()))
    if not actions.empty:
        end=readings['ReadTimestamp'].max()
        held=pd.concat([actions,pd.DataFrame([{**actions.iloc[-1].to_dict(),'time':max(end,actions.iloc[-1]['time'])}])],ignore_index=True)
        axes[0].step(held['time'],held['T_set'],where='post',label='T_set')
        axes[1].step(held['time'],held['fan_level'].map(fans),where='post')
        axes[7].step(held['time'],held['control_policy'].map({p:i for i,p in enumerate(policy_labels)}),where='post')
        axes[7].set_yticks(range(len(policy_labels)),policy_labels)
        # Mark changes, not every repeated request.
        changed=actions[['T_set','fan_level','ac_on','control_policy']].ne(actions[['T_set','fan_level','ac_on','control_policy']].shift()).any(axis=1)
        for ts in actions.loc[changed,'time']:
            for ax in axes: ax.axvline(ts,color='gray',alpha=.25,linewidth=.6)
    axes[1].set_yticks(list(fans.values()),list(fans))
    groups=[(2,'temperature',[f'Sensor_{i:02d}' for i in range(1,7)]),(3,'temperature',['Sensor_08','Sensor_10']),(4,'velocity',[f'Sensor_{i}' for i in range(28,34)]),(5,'power',['Sensor_37']),(6,'power',['Sensor_34','Sensor_35','Sensor_36'])]
    for index,measurement,sensors in groups:
        for sensor in sensors:
            subset=readings[(readings['Measurement']==measurement)&(readings['SensorID']==sensor)]
            axes[index].plot(subset['ReadTimestamp'],subset['Value'],label=sensor)
        axes[index].legend(loc='upper left',bbox_to_anchor=(1.01,1),fontsize=8)
    for ax,label in zip(axes,['Setpoint (°C)','Fan','Room (°C)','Supply (°C)','Supply (m/s)','AC (W)','Servers (W)','Policy']):
        ax.set_ylabel(label);ax.grid(alpha=.2)
    axes[-1].set_xlabel('Time (UTC) · simulated; original per-device read times')
    fig.suptitle(directory.name+' · closed-loop experiment')
    if save_to:fig.savefig(save_to,dpi=140)
    return fig

def compare_policies(directories):
    result=[]
    for directory in directories:
        path=Path(directory)
        if not (path/'aligned_dataset.csv').exists():continue
        frame=pd.read_csv(path/'aligned_dataset.csv')
        cols=[f'temperature__Sensor_{i:02d}' for i in range(1,7)]
        cols=[c for c in cols if c in frame]
        if not cols:continue
        frame['room_mean']=frame[cols].mean(axis=1)
        for policy,group in frame.groupby('control_policy'):
            result.append({'run':path.name,'policy':policy,'samples':len(group),'mean_room_C':group['room_mean'].mean(),'max_room_C':group['room_mean'].max(),'mean_ac_W':group['power__Sensor_37'].mean() if 'power__Sensor_37' in group else None})
    return pd.DataFrame(result)
