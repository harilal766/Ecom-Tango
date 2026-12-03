from django.shortcuts import render

from dashboard.d_models import StoreProfile, ReportProfile
from .models import SpapiCredential

from sp_api.api import Orders, ReportsV2
from sp_api.base.reportTypes import ReportType
from sp_api.base.marketplaces import Marketplaces
from sp_api.util import load_all_pages, throttle_retry

from utils import iso_8601_converter, iso_8601_timestamp
import pandas as pd 
import time, requests

from io import StringIO, BytesIO

amazon_reports_trial = {
    "Order" : {
        "based on purchase date" : ReportType.GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL
    },
    "Return" : {
        "based on return requested date" : ReportType.GET_FLAT_FILE_RETURNS_DATA_BY_RETURN_DATE
    } 
}

generatable_amazon_report_types = {
    "Order Report" : ReportType.GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL,
    "Return Report" : ReportType.GET_FLAT_FILE_RETURNS_DATA_BY_RETURN_DATE
}

permitted_amazon_order_types = [
    "Unshipped", "Shipped"
]



# Create your views here.
class SpapiBase:
    def __init__(self,credentials:dict):
        self.credentials = credentials

class SpapiOrderClient(SpapiBase):
    def __init__(self,credentials:dict):
        super().__init__(credentials=credentials)
        self.api_model = Orders(
            credentials=self.credentials,
            marketplace=Marketplaces.IN
        )
    
    @throttle_retry()
    @load_all_pages()
    def load_all_orders(self,**kwargs):
        try:
            return self.api_model.get_orders(**kwargs)
        except Exception as e:
            print(e)
            
    def get_all_orders(self,**kwargs):
        orders_list = []
        try:
            orders_response = self.load_all_orders(**kwargs)
            if orders_response:
                print(orders_response)
                for page in orders_response:
                    orders_list += (
                        page.payload.get('Orders',[])
                    )
        except Exception as e:
            print(e)
        else:
            return orders_list
        
    def get_order_ids(self, **kwargs):
        order_ids = []
        try:
            orders = self.get_all_orders(
                **kwargs
            )
            if orders:
                for order in orders:
                    if type(order) == dict:
                        id = order.get("AmazonOrderId", None)
                        if id:
                            order_shipdate = order.get("LatestShipDate", None)
                            order_payment_method = order.get('PaymentMethods',None)
                            
                            print(f'id : {id} - shipdate : {order_shipdate}')
                            kwarg_shipdate = kwargs.get('LatestShipDate', None)
                            if order_shipdate == kwarg_shipdate: #and order_shipdate == kwargs['LatestShipDate']:
                                order_ids.append(id)
            else:
                print(f"Orders returned None.")
        except Exception as e:
            print(f'Id Error : ', e)
        else:
            return order_ids
        
    def get_shipping_dates(self):
        """_summary_
        The shipping dates will be 3 types, yesterday, today, and tomorrow. 
        Atleast these 3 kinds should be present.

        Returns:
            list : shipping dates sorted in ascending order.
        """
        date_list = []
        try:
            past_orders = self.api_model.get_orders(CreatedAfter = iso_8601_timestamp(-4))
            present_orders = self.api_model.get_orders(CreatedAfter = iso_8601_timestamp(-1))
            
            orders = past_orders.payload.get("Orders") + present_orders.payload.get("Orders")
            #orders = self.get_all_orders(CreatedAfter = iso_8601_timestamp(-3))
            if orders:
                for order in orders:
                    earliest_date = order['EarliestShipDate']
                    latest_date = order["LatestShipDate"]
                    if latest_date not in date_list:
                        date_list.append(latest_date)
                #print(f'Dates : {date_list}')
        except Exception as e:
            print(e)
        else:
            return sorted(date_list)
            
    
    def get_order_df(self,**kwargs):
        df = None, 
        try:
            orders = self.api_model.get_orders(**kwargs)
            orders = orders.payload.get("Orders")
            df = pd.DataFrame(orders)
        except Exception as e:
            print(e)
        else:
            return df 

class SpapiReportClient(SpapiBase):
    def __init__(self,credentials:dict):
        super().__init__(credentials=credentials)
        self.api_model = ReportsV2(
            credentials=self.credentials,
            marketplace=Marketplaces.IN
        )
    
    def create_report_id(self,reportType,dataStartTime,dataEndTime = None):
        id = None
        try:
            report_details = self.api_model.create_report(
                reportType = reportType,
                dataStartTime = dataStartTime,
                dataEndTime = dataEndTime
            )
            if report_details:
                id = report_details.payload.get("reportId",None)
                
        except Exception as e:
            print(e)
        else:
            return id
            
    def create_report_df(self,reportId = None,reportDocumentId = None,LatestShipDate= None,PaymentMethod=None):
        df = None
        try:
            if reportId and reportDocumentId == None:
                while True:
                    report_details = self.api_model.get_report(reportId=reportId)
                    report_status = report_details.payload.get("processingStatus")
                    time.sleep(5)
                    if report_status == "DONE":
                        doc_id = report_details.payload.get('reportDocumentId')
                        report_url = self.api_model.get_report_document(
                            reportDocumentId=doc_id
                        ).payload.get('url')
                                
                        df = pd.read_csv(
                            StringIO(requests.get(report_url).text),
                            sep = '\t'
                        )
                        break
                    elif report_status == 'CANCELLED':
                        print("Cancelled")
                        break
                    
                if "order" in ReportType:
                    order_client = SpapiOrderClient(credentials=self.credentials)
                    ids = order_client.get_order_ids(
                        CreatedBefore = report_details["dataStartTime"],
                        CreatedAfter = report_details["dataEndTime"]
                    )
        except Exception as e:
            print(e)
        else:
            if df is None:
                print(report_details)
            return df