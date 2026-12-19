from fastapi import FastAPI,Depends,HTTPException,Query,Request
from sqlalchemy import create_engine
from sqlalchemy import Column,String,Integer,Date
from sqlalchemy.orm import sessionmaker,Session,declarative_base
from fastapi.security import OAuth2PasswordRequestForm,OAuth2PasswordBearer
from passlib.context import CryptContext
from jose import jwt ,JWTError
from datetime import datetime,timedelta,timezone,date
from pydantic import BaseModel,EmailStr,field_validator,Field
from sqlalchemy import ForeignKey
from typing import Optional,Literal
import time
from dotenv import load_dotenv
import os
from fastapi.middleware.cors import CORSMiddleware

from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from fastapi.responses import JSONResponse

#Load environment variable
load_dotenv()
ALGORITHM=os.getenv("algorithm")
DB_CONNECTION=os.getenv("db_connection")
SECRET_KEY=os.getenv("secret_key")
EXPIRY_TIME=30

#create engine DB CONNECTION
engine=create_engine(DB_CONNECTION)

#make session
session_local=sessionmaker(bind=engine)

#For base model
base=declarative_base()

#create table for login
class user_detail(base):
    __tablename__="users"
    id=Column(Integer,primary_key=True)
    name=Column(String,nullable=False)
    email=Column(String,unique=True,nullable=False)
    password=Column(String,nullable=False)

#create table for task
class TaskModel(base):
    __tablename__="task"
    id=Column(Integer,primary_key=True)
    title=Column(String,nullable=False)
    description=Column(String)   
    status=Column(String,nullable=False)
    due_date=Column(Date,nullable=False)
    user_id=Column(Integer,ForeignKey("users.id"),nullable=False)#Foreign Key ka format hota hai "table_name.column_name"

#
base.metadata.create_all(bind=engine)

#Dependency db session provide 
def get_db():
    db = session_local()
    try:
        yield db
    finally:
        db.close()

app=FastAPI()

#Rate limiting 

#limiter setup
limiter=Limiter(key_func=get_remote_address)
app.state.limiter=limiter

#Error handler 
@app.exception_handler(RateLimitExceeded)
def set_limit(request:Request,exc:RateLimitExceeded):
    return JSONResponse(status_code=429
                        ,content={"details":"Too many Requests"})

#add cors
app.add_middleware(CORSMiddleware,
                   allow_origins="http://127.0.0.1:5501/index.html",
                   allow_credentials=["*"],
                   allow_methods=["*"],
                   allow_headers=["*"])

#middleware
@app.middleware("http")
async def add_middleware(request:Request,call_next):
    start_time=time.time()
    response=await call_next(request)
    process_time=time.time()-start_time
    print(process_time)
    print(request.method)     
    print(request.url)  
    print(response.status_code) 
    return response

#hashing algorithm setup 
pwd_context=CryptContext(schemes="bcrypt",deprecated="auto")

#save hashpassword
def hash_password(password:str):
    return pwd_context.hash(password)

#token extraction from client
oauth_schema=OAuth2PasswordBearer(tokenUrl="login")

#verify password
def verify_password(plain_passowrd,hash_password):
    return pwd_context.verify(plain_passowrd,hash_password)

#create token
def create_token(data:dict):
    to_encode=data.copy()
    expiry_time=datetime.now(timezone.utc)+timedelta(minutes=EXPIRY_TIME)
    to_encode.update({"exp":expiry_time})
    token=jwt.encode(to_encode,SECRET_KEY,algorithm=ALGORITHM)
    return token

#verify token
def verify_token(token:str=Depends(oauth_schema)):
    try:
        payload=jwt.decode(token,SECRET_KEY,algorithms=[ALGORITHM])
        email=payload.get("sub")
        if email is None:
            raise HTTPException(status_code=401,detail="email not found")
        return email
    except JWTError:
        raise HTTPException(status_code=401,detail="token Invalid")
    
#pydantic for user register
class user_register(BaseModel):
    name:str
    email:EmailStr
    password:str=Field(min_length=6)

    @field_validator("email")
    @classmethod
    def email_validate(cls,value):
        if not value.endswith('@gmail.com'):
            raise ValueError("Only gmail is allowed")
        return value

#user register
@app.post("/register")
@limiter.limit("3/minute")
def register(request:Request,user:user_register,db:Session=Depends(get_db)):
    existing_user=db.query(user_detail).filter(user_detail.email==user.email).first()
    name=user.name
    email=user.email
    password=user.password
    if existing_user:
        raise HTTPException(status_code=400,detail="email already exists")
    user_data=user_detail(name=name,email=email,password=hash_password(password))
    db.add(user_data)
    db.commit()
    db.refresh(user_data)
    # send_email(user_data.email,"Welcome to Task Management!",f"<h2>Hello {user_data.name}!</h2><h4>Developed by Taufique Hayat | B.Tech Computer Science and Engineering student at Katihar Engineering College</h4><p>Your account has been created successfully.</p>")
    return {"message":"you have sucessfully registerd! "}

#user login
@app.post("/login")
@limiter.limit("5/minute")
def login(request:Request,user_data:OAuth2PasswordRequestForm=Depends(),db:Session=Depends(get_db)):
    ip=request.client.host
    print("Client Ip: ",ip)
    user=db.query(user_detail).filter(user_detail.email==user_data.username).first()
    if not user:
        raise HTTPException(status_code=404,detail="email not founds")
    if not verify_password(user_data.password,user.password):
        raise HTTPException(status_code=401,detail="Incorrect password")
    token=create_token({"sub":user_data.username})
    return {"access_token":token,
            "token_type":"bearer"
            }

@app.get("/")
def home():
    return{"message":"Welcome to Task Management System API"}

class TaskCreate(BaseModel):
    title:str
    description:Optional[str]=None
    status:Literal['pending','progress','completed']
    due_date:date

@app.post("/create_task")
def create_task(task:TaskCreate,db:Session=Depends(get_db),email=Depends(verify_token)):
    title=task.title
    description=task.description
    status=task.status
    due_date=task.due_date
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=404,detail="user not found")
    user=TaskModel(title=title,description=description,status=status,due_date=due_date,user_id=current_user.id)
    db.add(user)
    db.commit()
    db.refresh(user)
    return{"message":"task sucessfully created! "}

@app.get("/get_task")
def get_all_task(db:Session=Depends(get_db),email=Depends(verify_token)):
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=404,detail="current user not found")
    data=db.query(TaskModel).filter(TaskModel.user_id==current_user.id).all()
    return data

@app.get("/get_task/{task_id}")
def get_single_task(task_id:int,db:Session=Depends(get_db),email=Depends(verify_token)):
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=404,detail="current user not found")
    data=db.query(TaskModel).filter(TaskModel.user_id==current_user.id,task_id==TaskModel.id).first()
    if data is None:
        raise HTTPException(status_code=404,detail="Task not found")
    return data

class TaskUpdate(BaseModel):
    title:str
    description:Optional[str]=None
    status:Literal['pending','progress','completed']
    due_date:date
@app.put("/update/{task_id}")
def update_task(update_task:TaskUpdate,task_id:int,db:Session=Depends(get_db),email=Depends(verify_token)):
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=404,detail="current user not found")
    data=db.query(TaskModel).filter(TaskModel.user_id==current_user.id,task_id==TaskModel.id).first()
    if data is None:
        raise HTTPException(status_code=404,detail="Task Not Found")
    data.title=update_task.title
    data.description=update_task.description
    data.status=update_task.status
    data.due_date=update_task.due_date
    db.commit()
    db.refresh(data)
    return {"message":"Task updated sucesssfully! "}

@app.delete("/task_delete/{task_id}")
def task_delete(task_id:int,db:Session=Depends(get_db),email=Depends(verify_token)):
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=404,detail="current user not found")
    data=db.query(TaskModel).filter(TaskModel.user_id==current_user.id,task_id==TaskModel.id).first()
    if data is None:
        raise HTTPException(status_code=404,detail="Task is not found")
    db.delete(data)
    db.commit()
    return{"message":"Task deleted sucessfuly! "}


# import resend
# RESEND_API_KEY=os.getenv("RESEND_API_KEY")

# #SDK Configuration
# resend.api_key=RESEND_API_KEY

# def send_email(toEmail,subject,message):
# #Parameters
#     parameter={"from":"onboarding@resend.dev",
#                "to":[toEmail],
#                "subject":subject,
#                "html":message
#                }
#     response=resend.Emails.send(parameter)
#     return response

#implement pagination
@app.get("/pagination") 
def page(page:int=Query(default=1,ge=1),limit:int=Query(default=1,le=100),db=Depends(get_db),email=Depends(verify_token)):
    current_user=db.query(user_detail).filter(user_detail.email==email).first()
    if current_user is None:
        raise HTTPException(status_code=401,detail="Unauthorised")
    
    #pagiantion logic
    skip=(page-1) * limit
    total_task=db.query(TaskModel).filter(TaskModel.user_id==current_user.id).count()
    total_pages=(total_task+limit-1)//limit
    next_page=page+1
    previous_page=page-1
    result=db.query(TaskModel).filter(TaskModel.user_id==current_user.id).offset(skip).limit(limit).all()
    return {"result":result,
            "total_task":total_task,
            "total_pages":total_pages,
            "next_page":next_page,
            "previous_page":previous_page}