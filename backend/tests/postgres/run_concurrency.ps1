# Dot-source only; no Docker or SQL starts until Invoke-BrainPgConcurrencyPair.
function New-BrainDockerPsql {
    param([string]$ContainerName, [string[]]$PsqlArgs, [switch]$Interactive)
    $si=[Diagnostics.ProcessStartInfo]::new(); $si.FileName='docker'; $si.UseShellExecute=$false
    $si.CreateNoWindow=$true; $si.RedirectStandardOutput=$true; $si.RedirectStandardError=$true
    $si.RedirectStandardInput=[bool]$Interactive
    foreach($arg in (@('exec')+$(if($Interactive){@('-i')}else{@()})+@($ContainerName,'psql','--no-psqlrc','--set=ON_ERROR_STOP=1','--set=VERBOSITY=verbose','--username','postgres','--dbname','brain_test')+$PsqlArgs)){[void]$si.ArgumentList.Add($arg)}
    $p=[Diagnostics.Process]::new();$p.StartInfo=$si
    if(-not $p.Start()){throw 'Could not start docker exec/psql.'}
    [pscustomobject]@{Process=$p;OutTask=$p.StandardOutput.ReadToEndAsync();ErrTask=$p.StandardError.ReadToEndAsync();Started=[DateTimeOffset]::UtcNow}
}

function Stop-BrainProcess {
    param($Session,[int]$TimeoutSeconds=5,[switch]$Force)
    if($null -eq $Session -or $Session.Process.HasExited){return}
    if($Force){try{$Session.Process.Kill($true)}catch{}}
    else {try{if($Session.Process.StartInfo.RedirectStandardInput){$Session.Process.StandardInput.Close()}}catch{}}
    if(-not $Session.Process.WaitForExit($TimeoutSeconds*1000)){
        try{$Session.Process.Kill($true)}catch{}
        [void]$Session.Process.WaitForExit(5000)
    }
}

function Complete-BrainProcess {
    param($Session,[int]$TimeoutSeconds)
    $timedOut=-not $Session.Process.WaitForExit($TimeoutSeconds*1000)
    if($timedOut){Stop-BrainProcess $Session 2 -Force}
    $stdout=$Session.OutTask.GetAwaiter().GetResult();$stderr=$Session.ErrTask.GetAwaiter().GetResult()
    $all="$stdout`n$stderr";$state=$null
    if($all -match '(?i)SQL state:\s*([0-9A-Z]{5})'){$state=$Matches[1].ToUpperInvariant()}
    $code=if($timedOut){$null}else{$Session.Process.ExitCode}
    [pscustomobject]@{ExitCode=$code;Outcome=$(if($timedOut){'timed_out'}elseif($code -eq 0){'completed'}else{'error'});TimedOut=$timedOut;DurationMilliseconds=([DateTimeOffset]::UtcNow-$Session.Started).TotalMilliseconds;SqlState=$state;Output=$all.Trim();Exited=$Session.Process.HasExited}
}

function Invoke-BrainProbe {
    param([string]$ContainerName,[string]$Sql)
    $p=New-BrainDockerPsql $ContainerName @('-X','-At','-c',$Sql)
    Complete-BrainProcess $p 5
}

function Get-BrainBackendPid {
    param([string]$ContainerName,[string]$ApplicationName,[DateTimeOffset]$Deadline)
    do {
        $q="SELECT pid FROM pg_catalog.pg_stat_activity WHERE application_name='$ApplicationName' AND state='active'"
        $r=Invoke-BrainProbe $ContainerName $q
        if($r.ExitCode -ne 0){throw "Could not inspect backend PID for $ApplicationName`: $($r.Output)"}
        $pids=@($r.Output.Trim() -split '\s+' | Where-Object {$_ -match '^\d+$'})
        if($pids.Count -eq 1){return [int]$pids[0]}
        if($pids.Count -gt 1){throw "Application name $ApplicationName matched multiple backend PIDs."}
        Start-Sleep -Milliseconds 100
    }while([DateTimeOffset]::UtcNow -lt $Deadline)
    throw "Timed out waiting for backend PID for $ApplicationName."
}

function Wait-BrainSignal {
    param([string]$ContainerName,[string]$Sql,[DateTimeOffset]$Deadline,[string]$Description)
    do {
        $r=Invoke-BrainProbe $ContainerName $Sql
        if($r.ExitCode -ne 0){throw "Signal query failed ($Description): $($r.Output)"}
        if($r.Output.Trim() -eq '1'){return}
        Start-Sleep -Milliseconds 100
    }while([DateTimeOffset]::UtcNow -lt $Deadline)
    throw "Timed out waiting for $Description."
}

function Invoke-BrainPgConcurrencyPair {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Scenario,
        [Parameter(Mandatory)][string]$SessionASql,
        [Parameter(Mandatory)][string]$SessionBSql,
        [Parameter(Mandatory)][string]$FinalStateSql,
        [string]$ContainerName='brain-pgtest',
        [ValidateRange(5,900)][int]$ProcessTimeoutSeconds=60,
        [ValidateRange(1,120)][int]$SignalTimeoutSeconds=20
    )
    $a=$null;$b=$null;$gate1=$null;$gate2=$null;$ra=$null;$rb=$null;$failure=$null;$ready=$false
    $tag=[Guid]::NewGuid().ToString('N');$appA="brain_target_${tag}_a";$appB="brain_target_${tag}_b"
    try {
        # Gate 1 is reached by A's mutation trigger after it locks its row.
        # Gate 2 is B's explicit pre-operation barrier in a separate key space.
        $gate1=New-BrainDockerPsql $ContainerName @('-X') -Interactive
        $gate1.Process.StandardInput.WriteLine("SELECT pg_catalog.set_config('application_name','brain_gate_${tag}_1',false); SELECT pg_catalog.pg_advisory_lock(87321,1);")
        $gate1.Process.StandardInput.Flush()
        $gate2=New-BrainDockerPsql $ContainerName @('-X') -Interactive
        $gate2.Process.StandardInput.WriteLine("SELECT pg_catalog.set_config('application_name','brain_gate_${tag}_2',false); SELECT pg_catalog.pg_advisory_lock(87322,2); SELECT pg_catalog.pg_advisory_lock(87321,2);")
        $gate2.Process.StandardInput.Flush()
        foreach($spec in @(@("brain_gate_${tag}_1",87321,1),@("brain_gate_${tag}_2",87322,2),@("brain_gate_${tag}_2",87321,2))){
            $gapp=$spec[0];$class=[int]$spec[1];$obj=[int]$spec[2];$deadline=[DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds)
            $q="SELECT count(*) FROM pg_catalog.pg_locks l JOIN pg_catalog.pg_stat_activity a USING(pid) WHERE a.application_name='$gapp' AND l.locktype='advisory' AND l.granted AND l.classid=$class AND l.objid=$obj AND l.objsubid=2"
            Wait-BrainSignal $ContainerName $q $deadline "gate lock $class/$obj held by $gapp"
        }

        $aSql="SELECT pg_catalog.set_config('application_name','$appA',false); BEGIN; SELECT pg_catalog.set_config('brain_test.pause_lock_key','1',false);`n$SessionASql`nCOMMIT;"
        $a=New-BrainDockerPsql $ContainerName @('-X','-c',$aSql)
        $pidA=Get-BrainBackendPid $ContainerName $appA ([DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds))
        $qA="SELECT count(*) FROM pg_catalog.pg_locks l JOIN pg_catalog.pg_stat_activity a USING(pid) WHERE a.pid=$pidA AND a.application_name='$appA' AND a.state='active' AND l.locktype='advisory' AND NOT l.granted AND l.classid=87321 AND l.objid=1 AND l.objsubid=2"
        Wait-BrainSignal $ContainerName $qA ([DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds)) "session A pid $pidA at fixture barrier 1"

        $bSql="SELECT pg_catalog.set_config('application_name','$appB',false); BEGIN; SELECT pg_catalog.set_config('brain_test.pause_lock_key','2',false); SELECT pg_catalog.pg_advisory_xact_lock(87322,2);`n$SessionBSql`nCOMMIT;"
        $b=New-BrainDockerPsql $ContainerName @('-X','-c',$bSql)
        $pidB=Get-BrainBackendPid $ContainerName $appB ([DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds))
        $qB="SELECT count(*) FROM pg_catalog.pg_locks l JOIN pg_catalog.pg_stat_activity a USING(pid) WHERE a.pid=$pidB AND a.application_name='$appB' AND a.state='active' AND l.locktype='advisory' AND NOT l.granted AND l.classid=87322 AND l.objid=2 AND l.objsubid=2"
        Wait-BrainSignal $ContainerName $qB ([DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds)) "session B pid $pidB at pre-operation barrier 2"
        $ready=$true

        # Both required PID+application_name signals are now proven. Release B's
        # pre-operation gate, then require B to reach hook 2 or block on A's PID.
        $gate2.Process.StandardInput.WriteLine('SELECT pg_catalog.pg_advisory_unlock(87322,2);');$gate2.Process.StandardInput.Flush()
        $qNext="SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_locks l JOIN pg_catalog.pg_stat_activity a USING(pid) WHERE a.pid=$pidB AND a.application_name='$appB' AND l.locktype='advisory' AND NOT l.granted AND l.classid=87321 AND l.objid=2 AND l.objsubid=2) OR EXISTS (SELECT 1 FROM pg_catalog.pg_stat_activity a WHERE a.pid=$pidB AND a.application_name='$appB' AND a.wait_event_type='Lock' AND $pidA = ANY(pg_catalog.pg_blocking_pids(a.pid))) THEN 1 ELSE 0 END"
        Wait-BrainSignal $ContainerName $qNext ([DateTimeOffset]::UtcNow.AddSeconds($SignalTimeoutSeconds)) "session B pid $pidB at fixture barrier 2 or blocked by session A pid $pidA"
    } catch { $failure=$_.Exception.Message }
    finally {
        if(-not $ready){
            if($null -ne $a){Stop-BrainProcess $a 1 -Force};if($null -ne $b){Stop-BrainProcess $b 1 -Force}
        }
        foreach($g in @($gate1,$gate2)){
            if($null -ne $g -and -not $g.Process.HasExited){
                if($ready){
                    try { if($g.Process.Id -eq $gate1.Process.Id){$g.Process.StandardInput.WriteLine('SELECT pg_catalog.pg_advisory_unlock(87321,1);')}else{$g.Process.StandardInput.WriteLine('SELECT pg_catalog.pg_advisory_unlock(87321,2); SELECT pg_catalog.pg_advisory_unlock(87322,2);')};$g.Process.StandardInput.WriteLine('\q');$g.Process.StandardInput.Flush() } catch {}
                }
                Stop-BrainProcess $g 5
            }
        }
        if($null -ne $a){$ra=Complete-BrainProcess $a $ProcessTimeoutSeconds};if($null -ne $b){$rb=Complete-BrainProcess $b $ProcessTimeoutSeconds}
    }
    if($failure){throw "Concurrency synchronization failed for '$Scenario': $failure"}
    if(($null -ne $a -and -not $ra.Exited)-or($null -ne $b -and -not $rb.Exited)){throw 'Target process did not terminate; final-state query skipped.'}
    $f=New-BrainDockerPsql $ContainerName @('-X','-c',$FinalStateSql);$rf=Complete-BrainProcess $f $ProcessTimeoutSeconds
    [pscustomobject]@{Scenario=$Scenario;SessionA=$ra;SessionB=$rb;FinalState=$rf;DeadlockDetected=($ra.SqlState -eq '40P01'-or $rb.SqlState -eq '40P01');UniqueViolation=($ra.SqlState -eq '23505'-or $rb.SqlState -eq '23505')}
}
