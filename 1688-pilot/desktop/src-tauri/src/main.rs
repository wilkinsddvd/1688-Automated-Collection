#![cfg_attr(not(debug_assertions),windows_subsystem="windows")]
use serde::{Deserialize,Serialize};use std::{fs,process::Command};use tauri::{AppHandle,Manager};
#[derive(Serialize,Deserialize)]struct Rules{name:String,keywords:Vec<String>,min_price:f64,max_price:f64,max_moq:u32,exclude_words:Vec<String>}
#[tauri::command]
fn start_collection(app:AppHandle,rules:Rules)->Result<String,String>{let d=app.path().app_data_dir().map_err(|e|e.to_string())?;fs::create_dir_all(&d).map_err(|e|e.to_string())?;let f=d.join("rules.json");fs::write(&f,serde_json::to_vec_pretty(&rules).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;let exe=app.path().resource_dir().map_err(|e|e.to_string())?.join("1688-collector.exe");if !exe.exists(){return Err(format!("采集器文件不存在: {}",exe.display()));}Command::new(exe).arg("--rules").arg(f).spawn().map_err(|e|e.to_string())?;Ok("已启动 Edge 采集。首次请先在浏览器中登录 1688。".into())}
#[tauri::command]fn open_logs(app:AppHandle)->Result<(),String>{let d=app.path().app_log_dir().map_err(|e|e.to_string())?;fs::create_dir_all(&d).map_err(|e|e.to_string())?;Command::new("explorer").arg(d).spawn().map_err(|e|e.to_string())?;Ok(())}
#[tauri::command]fn check_update()->String{"自动更新需设置 Tauri updater 签名密钥和 HTTPS 更新源。".into()}
fn main(){tauri::Builder::default().invoke_handler(tauri::generate_handler![start_collection,open_logs,check_update]).run(tauri::generate_context!()).expect("tauri error")}
