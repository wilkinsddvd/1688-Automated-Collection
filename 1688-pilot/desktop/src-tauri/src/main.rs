#![cfg_attr(not(debug_assertions),windows_subsystem="windows")]
use serde::Serialize; use std::{fs,process::Command};
#[derive(Serialize)] struct Rules{name:String,keywords:Vec<String>,min_price:f64,max_price:f64,max_moq:u32,exclude_words:Vec<String>}
#[tauri::command]
fn start_collection(app: tauri::AppHandle, rules:Rules)->Result<String,String>{
 let dir=dirs::data_local_dir().ok_or("找不到用户目录")?.join("1688-sourcing"); fs::create_dir_all(&dir).map_err(|e|e.to_string())?;
 let file=dir.join("rules.json"); fs::write(&file,serde_json::to_vec_pretty(&rules).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
 let exe=app.path().resource_dir().map_err(|e|e.to_string())?.join("1688-collector.exe");
 if !exe.exists(){return Err(format!("采集器文件不存在: {}",exe.display()));}
 Command::new(exe).arg("--rules").arg(file).spawn().map_err(|e|format!("启动采集器失败: {e}"))?; Ok("已启动 Edge 和采集任务".into())
}
fn main(){tauri::Builder::default().invoke_handler(tauri::generate_handler![start_collection]).run(tauri::generate_context!()).expect("error running app")}
